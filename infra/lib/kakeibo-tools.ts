import * as agentcore from 'aws-cdk-lib/aws-bedrockagentcore';

/**
 * Tool schemas for the AgentCore Gateway Lambda target.
 *
 * Keep in sync with the tools in src/receipt_kakeibo/tools.py and the local MCP server
 * (src/receipt_kakeibo/server.py). The gateway schema has no date/time formats, so the
 * expected format is written in each description.
 */

const T = agentcore.SchemaDefinitionType;

const string = (description: string): agentcore.SchemaDefinition => ({ type: T.STRING, description });
const integer = (description: string): agentcore.SchemaDefinition => ({ type: T.INTEGER, description });

const DATE = 'Date as YYYY-MM-DD';

const ITEMS: agentcore.SchemaDefinition = {
  type: T.ARRAY,
  description: 'Lines on the receipt. A discount is a line with a negative amount',
  items: {
    type: T.OBJECT,
    properties: {
      name: string('Item name as printed'),
      amount: integer('Line amount in yen (unit price times quantity)'),
      quantity: integer('Quantity. Defaults to 1'),
    },
    required: ['name', 'amount'],
  },
};

const RECEIPT_FIELDS: Record<string, agentcore.SchemaDefinition> = {
  store: string('Store name'),
  purchased_on: string(`Purchase date. ${DATE}`),
  total: integer('Total in yen'),
  tax: integer('Tax in yen, if printed'),
  items: ITEMS,
  purchased_at_time: string('Printed purchase time as HH:MM, if printed'),
};

const NO_ARGS: agentcore.SchemaDefinition = { type: T.OBJECT, properties: {} };

export const KAKEIBO_TOOLS: agentcore.ToolDefinition[] = [
  {
    name: 'create_receipt',
    description: 'Register one receipt.',
    inputSchema: {
      type: T.OBJECT,
      properties: RECEIPT_FIELDS,
      required: ['store', 'purchased_on', 'total'],
    },
  },
  {
    name: 'get_receipt',
    description: 'Return one receipt, including its items.',
    inputSchema: {
      type: T.OBJECT,
      properties: { receipt_id: string('Receipt ID') },
      required: ['receipt_id'],
    },
  },
  {
    name: 'update_receipt',
    description:
      'Update a receipt. Only the fields passed are changed. items replaces all items; pass [] to remove them.',
    inputSchema: {
      type: T.OBJECT,
      properties: { receipt_id: string('Receipt ID'), ...RECEIPT_FIELDS },
      required: ['receipt_id'],
    },
  },
  {
    name: 'delete_receipt',
    description: 'Delete a receipt. This cannot be undone.',
    inputSchema: {
      type: T.OBJECT,
      properties: { receipt_id: string('Receipt ID') },
      required: ['receipt_id'],
    },
  },
  {
    name: 'list_receipts',
    description:
      'Search receipts by purchase date and store name. Items are not included; call get_receipt for them. ' +
      'Pass next_cursor from the previous result as cursor to get the next page.',
    inputSchema: {
      type: T.OBJECT,
      properties: {
        date_from: string(`First purchase date (inclusive). ${DATE}`),
        date_to: string(`Last purchase date (inclusive). ${DATE}`),
        store_contains: string('Part of the store name'),
        limit: integer('Receipts per page, 1 to 100. Defaults to 20'),
        cursor: string('next_cursor from the previous result'),
      },
    },
  },
  {
    name: 'summarize_spending',
    description: 'Total spending per month between two purchase dates (both inclusive).',
    inputSchema: {
      type: T.OBJECT,
      properties: {
        date_from: string(`First purchase date. ${DATE}`),
        date_to: string(`Last purchase date. ${DATE}`),
      },
      required: ['date_from', 'date_to'],
    },
  },
  {
    name: 'get_usage',
    description:
      "Return this month's tool calls and stored receipts, with their limits. " +
      'calls includes this call. A limit of null means no limit.',
    inputSchema: NO_ARGS,
  },
  {
    name: 'get_upload_url',
    description:
      'Return a presigned POST for uploading one receipt image to S3. Send it with curl: every entry ' +
      'of fields as a form field, then the image as the last field named file. The URL expires after ' +
      'expires_in seconds. Pass key to read_receipt_image after the upload.',
    inputSchema: {
      type: T.OBJECT,
      properties: { content_type: string('image/jpeg or image/png. Defaults to image/jpeg') },
    },
  },
  {
    name: 'read_receipt_image',
    description:
      'Read an uploaded receipt image with Textract. Nothing is saved. ' +
      'Returns the values read and warnings about amounts that do not add up.',
    inputSchema: {
      type: T.OBJECT,
      properties: { key: string('key from get_upload_url') },
      required: ['key'],
    },
  },
];
