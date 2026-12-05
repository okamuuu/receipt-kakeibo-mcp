import * as fs from 'fs';
import * as path from 'path';
import * as cdk from 'aws-cdk-lib/core';
import * as agentcore from 'aws-cdk-lib/aws-bedrockagentcore';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as s3 from 'aws-cdk-lib/aws-s3';
import { Construct } from 'constructs';
import { KAKEIBO_TOOLS } from './kakeibo-tools';

const SRC_DIR = path.join(__dirname, '..', '..', 'src');

// Where the OAuth sign-in returns to. Claude Code listens on localhost
// (`--callback-port 8080`); claude.ai custom connectors use the second one
const CALLBACK_URLS = ['http://localhost:8080/callback', 'https://claude.ai/api/mcp/auth_callback'];

// Set by the interceptor (src/receipt_kakeibo/interceptor.py), read by the Lambda target
const USER_HEADER = 'x-user-sub';

export class InfraStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // --- DynamoDB ---

    // Keep in sync with receipts_table_definition() in src/receipt_kakeibo/dynamodb.py.
    const receiptsTable = new dynamodb.Table(this, 'ReceiptsTable', {
      partitionKey: { name: 'pk', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'sk', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      // Delete the table (and its data) on `cdk destroy`.
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    receiptsTable.addLocalSecondaryIndex({
      indexName: 'by_date',
      sortKey: { name: 'by_date_sk', type: dynamodb.AttributeType.STRING },
      projectionType: dynamodb.ProjectionType.ALL,
    });

    // Keep in sync with usage_table_definition() in src/receipt_kakeibo/dynamodb.py.
    const usageTable = new dynamodb.Table(this, 'UsageTable', {
      partitionKey: { name: 'pk', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'sk', type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      // Delete the table (and its data) on `cdk destroy`.
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // The local MCP server (.mcp.json) takes these as
    // RECEIPT_KAKEIBO_RECEIPTS_TABLE / RECEIPT_KAKEIBO_USAGE_TABLE.
    new cdk.CfnOutput(this, 'ReceiptsTableName', { value: receiptsTable.tableName });
    new cdk.CfnOutput(this, 'UsageTableName', { value: usageTable.tableName });

    // --- S3: receipt images, uploaded with a presigned POST and read by Textract ---

    const imagesBucket = new s3.Bucket(this, 'ImagesBucket', {
      // Only presigned URLs and the tools' role can reach the images
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      // Images are needed only until the receipt is read and registered
      lifecycleRules: [{ expiration: cdk.Duration.days(3) }],
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    // The local MCP server (.mcp.json) takes this as RECEIPT_KAKEIBO_IMAGES_BUCKET
    new cdk.CfnOutput(this, 'ImagesBucketName', { value: imagesBucket.bucketName });

    // --- Lambda: the tools, and the interceptor that tells them who the user is ---

    const toolsFunction = this.pythonFunction('Tools', 'receipt_kakeibo.lambda_handler.handler');
    toolsFunction.addEnvironment('RECEIPT_KAKEIBO_RECEIPTS_TABLE', receiptsTable.tableName);
    toolsFunction.addEnvironment('RECEIPT_KAKEIBO_USAGE_TABLE', usageTable.tableName);
    toolsFunction.addEnvironment('RECEIPT_KAKEIBO_IMAGES_BUCKET', imagesBucket.bucketName);
    receiptsTable.grantReadWriteData(toolsFunction);
    usageTable.grantReadWriteData(toolsFunction);
    // PutObject is what the presigned POST is signed with; Textract reads the object
    // with the caller's permissions, so the function also needs GetObject
    imagesBucket.grantPut(toolsFunction);
    imagesBucket.grantRead(toolsFunction);
    // DetectDocumentText has no resource to scope to
    toolsFunction.addToRolePolicy(
      new iam.PolicyStatement({ actions: ['textract:DetectDocumentText'], resources: ['*'] }),
    );

    const interceptorFunction = this.pythonFunction(
      'Interceptor',
      'receipt_kakeibo.interceptor.handler',
    );

    // --- Cognito: sign in with email and password ---

    const userPool = new cognito.UserPool(this, 'UserPool', {
      // A new user pool defaults to Essentials; Lite is enough here and has a larger free tier
      featurePlan: cognito.FeaturePlan.LITE,
      // Only the developer creates users (scripts/create-test-user.sh), so nobody else
      // can sign in
      selfSignUpEnabled: false,
      signInAliases: { email: true },
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // The sign-in page: https://<prefix>.auth.ap-northeast-1.amazoncognito.com
    // The prefix must be unique in the region
    const domain = userPool.addDomain('Domain', {
      cognitoDomain: { domainPrefix: 'receipt-kakeibo-4m8t2w' },
    });

    // Claude signs in through this client. Claude Code runs on the user's machine and cannot
    // keep a secret, so the client has none and uses the authorization code flow with PKCE
    const client = userPool.addClient('ClaudeClient', {
      generateSecret: false,
      oAuth: {
        flows: { authorizationCodeGrant: true },
        scopes: [cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
        callbackUrls: CALLBACK_URLS,
      },
      supportedIdentityProviders: [cognito.UserPoolClientIdentityProvider.COGNITO],
    });

    // --- AgentCore Gateway: the MCP endpoint ---

    const gateway = new agentcore.Gateway(this, 'Gateway', {
      // Accept only tokens that Cognito issued to the client above
      authorizerConfiguration: agentcore.GatewayAuthorizer.usingCognito({
        userPool,
        allowedClients: [client],
      }),
      protocolConfiguration: agentcore.GatewayProtocol.mcp({
        instructions: fs.readFileSync(
          path.join(SRC_DIR, 'receipt_kakeibo', 'instructions.txt'),
          'utf-8',
        ),
      }),
      // The interceptor needs the Authorization header to read the user's `sub`
      interceptorConfigurations: [
        agentcore.LambdaInterceptor.forRequest(interceptorFunction, { passRequestHeaders: true }),
      ],
    });

    const target = gateway.addLambdaTarget('KakeiboTarget', {
      // Tool names reach Claude as kakeibo___<tool>
      gatewayTargetName: 'kakeibo',
      lambdaFunction: toolsFunction,
      toolSchema: agentcore.ToolSchema.fromInline(KAKEIBO_TOOLS),
    });
    // Let the interceptor's user header through to the Lambda. The L2 construct has no
    // option for this yet, so set it on the CloudFormation resource
    const cfnTarget = target.node.defaultChild as agentcore.CfnGatewayTarget;
    cfnTarget.metadataConfiguration = { allowedRequestHeaders: [USER_HEADER] };

    new cdk.CfnOutput(this, 'GatewayUrl', { value: gateway.gatewayUrl ?? 'unknown' });
    new cdk.CfnOutput(this, 'UserPoolId', { value: userPool.userPoolId });
    new cdk.CfnOutput(this, 'ClientId', { value: client.userPoolClientId });
    new cdk.CfnOutput(this, 'SignInDomain', { value: domain.baseUrl() });
  }

  /** A Python Lambda running code from src/. It needs no packages beyond boto3. */
  private pythonFunction(id: string, handler: string): lambda.Function {
    // Created here so `cdk destroy` deletes it too (the default log group is retained)
    const logGroup = new logs.LogGroup(this, `${id}Logs`, {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });
    return new lambda.Function(this, `${id}Function`, {
      runtime: lambda.Runtime.PYTHON_3_13,
      handler,
      code: lambda.Code.fromAsset(SRC_DIR, { exclude: ['**/__pycache__'] }),
      // Textract may take several seconds to read a receipt
      timeout: cdk.Duration.seconds(30),
      memorySize: 256,
      logGroup,
    });
  }
}
