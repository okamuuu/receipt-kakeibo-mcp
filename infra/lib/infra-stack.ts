import * as cdk from 'aws-cdk-lib/core';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import { Construct } from 'constructs';

export class InfraStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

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

    // Pass these to the MCP server as RECEIPT_KAKEIBO_RECEIPTS_TABLE / RECEIPT_KAKEIBO_USAGE_TABLE.
    new cdk.CfnOutput(this, 'ReceiptsTableName', { value: receiptsTable.tableName });
    new cdk.CfnOutput(this, 'UsageTableName', { value: usageTable.tableName });
  }
}
