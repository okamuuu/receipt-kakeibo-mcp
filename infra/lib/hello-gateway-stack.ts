import * as path from 'path';
import * as cdk from 'aws-cdk-lib/core';
import * as agentcore from 'aws-cdk-lib/aws-bedrockagentcore';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

/**
 * Experiment: the smallest AgentCore Gateway with one Lambda tool.
 *
 * No inbound auth, so anyone with the URL can call `hello`. It touches no data.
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

    const gateway = new agentcore.Gateway(this, 'Gateway', {
      authorizerConfiguration: agentcore.GatewayAuthorizer.withNoAuth(),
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
  }
}
