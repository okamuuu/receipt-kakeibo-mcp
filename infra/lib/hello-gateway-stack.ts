import * as path from 'path';
import * as cdk from 'aws-cdk-lib/core';
import * as agentcore from 'aws-cdk-lib/aws-bedrockagentcore';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

// Claude Code listens here for the OAuth redirect (`claude mcp add --callback-port 8080`)
const CLAUDE_CODE_CALLBACK_URL = 'http://localhost:8080/callback';

// OAuth client in the Google Cloud project `personal-mcp`. The ID is not secret
const GOOGLE_OAUTH_CLIENT_ID =
  '165639000998-k2lti29dv16dmpqsnlgbmh0ki6to11pu.apps.googleusercontent.com';
// Created by hand in the console, outside any stack, so `cdk destroy` keeps it.
// Key/value pairs: client_id and client_secret
const GOOGLE_OAUTH_CLIENT_SECRET_NAME = 'personal-mcp/google-oauth-client-secret';

/**
 * Experiment: the smallest AgentCore Gateway with one Lambda tool.
 *
 * Callers sign in with Cognito (email and password, or Google). `hello` touches no data.
 * Remove with `npx cdk destroy HelloGateway` when done.
 */
export class HelloGatewayStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // Created here so `cdk destroy` deletes it too (the default log group is retained)
    const logGroup = new logs.LogGroup(this, 'HelloFunctionLogs', {
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const fn = new lambda.Function(this, 'HelloFunction', {
      runtime: lambda.Runtime.PYTHON_3_13,
      // src/ is uploaded as is, so the handler is named from the package
      handler: 'receipt_kakeibo.hello.handler',
      code: lambda.Code.fromAsset(path.join(__dirname, '..', '..', 'src'), {
        exclude: ['**/__pycache__'],
      }),
      logGroup,
    });

    const userPool = new cognito.UserPool(this, 'UserPool', {
      // A new user pool defaults to Essentials; Lite is enough here and has a larger free tier
      featurePlan: cognito.FeaturePlan.LITE,
      // Users are created by the developer, not by signing up
      selfSignUpEnabled: false,
      signInAliases: { email: true },
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // The sign-in page: https://<prefix>.auth.ap-northeast-1.amazoncognito.com
    // The prefix must be unique in the region
    const domain = userPool.addDomain('Domain', {
      cognitoDomain: { domainPrefix: 'hello-gateway-7k3q9x' },
    });

    // Sign in with Google. Google sends the result back to the Cognito domain
    // (<domain>/oauth2/idpresponse), which is registered as a redirect URI in Google
    const google = new cognito.UserPoolIdentityProviderGoogle(this, 'Google', {
      userPool,
      clientId: GOOGLE_OAUTH_CLIENT_ID,
      // Refer to the secret by name. Secret.fromSecretNameV2 builds an ARN without the
      // random suffix, and CloudFormation could not find the secret with it
      clientSecretValue: cdk.SecretValue.secretsManager(GOOGLE_OAUTH_CLIENT_SECRET_NAME, {
        jsonField: 'client_secret',
      }),
      scopes: ['openid', 'email', 'profile'],
      attributeMapping: { email: cognito.ProviderAttribute.GOOGLE_EMAIL },
    });

    // Claude Code signs in through this client. It runs on the user's machine and cannot
    // keep a secret, so the client has none and uses the authorization code flow with PKCE
    const client = userPool.addClient('ClaudeCodeClient', {
      generateSecret: false,
      oAuth: {
        flows: { authorizationCodeGrant: true },
        scopes: [cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
        callbackUrls: [CLAUDE_CODE_CALLBACK_URL],
      },
      // The sign-in page offers both: email and password, and Google
      supportedIdentityProviders: [
        cognito.UserPoolClientIdentityProvider.COGNITO,
        cognito.UserPoolClientIdentityProvider.GOOGLE,
      ],
    });
    // The client can only name Google once the provider exists
    client.node.addDependency(google);

    // The authorizer type cannot be changed on an existing gateway. The ID changed from
    // 'Gateway' to 'AuthGateway' when Cognito was added, so that a new gateway is created
    const gateway = new agentcore.Gateway(this, 'AuthGateway', {
      // Accept only tokens that Cognito issued to the client above
      authorizerConfiguration: agentcore.GatewayAuthorizer.usingCognito({
        userPool,
        allowedClients: [client],
      }),
      protocolConfiguration: agentcore.GatewayProtocol.mcp({
        instructions: 'Experiment gateway. Call hello to get a greeting.',
      }),
    });

    gateway.addLambdaTarget('HelloTarget', {
      gatewayTargetName: 'hello',
      lambdaFunction: fn,
      toolSchema: agentcore.ToolSchema.fromInline([
        {
          name: 'hello',
          description: 'Return a greeting.',
          inputSchema: { type: agentcore.SchemaDefinitionType.OBJECT, properties: {} },
        },
      ]),
    });

    new cdk.CfnOutput(this, 'GatewayUrl', { value: gateway.gatewayUrl ?? 'unknown' });
    new cdk.CfnOutput(this, 'UserPoolId', { value: userPool.userPoolId });
    new cdk.CfnOutput(this, 'ClientId', { value: client.userPoolClientId });
    new cdk.CfnOutput(this, 'SignInDomain', { value: domain.baseUrl() });
  }
}
