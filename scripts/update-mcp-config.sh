#!/usr/bin/env bash
# Point the Claude Code MCP settings at the deployed ReceiptKakeibo stack.
#
# Usage: scripts/update-mcp-config.sh   (make deploy runs it)
# It also prints what to enter for a claude.ai custom connector.
# - .mcp.json: the local server (receipt-kakeibo) gets the stack's table and bucket names.
#   Copied from .mcp.json.example when it does not exist
# - kakeibo-aws (user scope): registered again, because a new stack has a new gateway URL,
#   client ID and user pool. Cognito Lite has no dynamic client registration, so the
#   client ID and the metadata URL are given here
set -euo pipefail

STACK="ReceiptKakeibo"
REGION="ap-northeast-1"
LOCAL_SERVER="receipt-kakeibo"
GATEWAY_SERVER="kakeibo-aws"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="$ROOT/.mcp.json"

OUTPUTS=$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs" --output json)
output() {
  echo "$OUTPUTS" | jq -er --arg key "$1" '.[] | select(.OutputKey == $key) | .OutputValue'
}

# --- .mcp.json (the local server) ---

[ -f "$CONFIG" ] || cp "$ROOT/.mcp.json.example" "$CONFIG"
if ! jq -e --arg name "$LOCAL_SERVER" '.mcpServers[$name]' "$CONFIG" > /dev/null; then
  echo "$CONFIG has no server named $LOCAL_SERVER" >&2
  exit 1
fi

TMP=$(mktemp)
jq --arg name "$LOCAL_SERVER" \
  --arg region "$REGION" \
  --arg receipts "$(output ReceiptsTableName)" \
  --arg usage "$(output UsageTableName)" \
  --arg images "$(output ImagesBucketName)" \
  '.mcpServers[$name].env += {
     AWS_REGION: $region,
     RECEIPT_KAKEIBO_RECEIPTS_TABLE: $receipts,
     RECEIPT_KAKEIBO_USAGE_TABLE: $usage,
     RECEIPT_KAKEIBO_IMAGES_BUCKET: $images
   }' "$CONFIG" > "$TMP"
mv "$TMP" "$CONFIG"
echo "Updated .mcp.json ($LOCAL_SERVER)"

# --- kakeibo-aws (the gateway) ---

GATEWAY_URL=$(output GatewayUrl)
CLIENT_ID=$(output ClientId)
SERVER_JSON=$(jq -n \
  --arg url "$GATEWAY_URL" \
  --arg client "$CLIENT_ID" \
  --arg metadata "https://cognito-idp.$REGION.amazonaws.com/$(output UserPoolId)/.well-known/openid-configuration" \
  '{type: "http", url: $url,
    oauth: {clientId: $client, callbackPort: 8080, authServerMetadataUrl: $metadata,
            scopes: "openid email"}}')

# There is no command to change a registration, so remove it (if any) and add it again
claude mcp remove "$GATEWAY_SERVER" -s user > /dev/null 2>&1 || true
claude mcp add-json -s user "$GATEWAY_SERVER" "$SERVER_JSON" > /dev/null
echo "Registered $GATEWAY_SERVER: $GATEWAY_URL"
echo "Restart Claude Code and sign in from /mcp"

# --- claude.ai (the browser) ---
# Settings are not shared with Claude Code, so the connector is added by hand

echo
echo "To use it from claude.ai: Settings > Connectors > Add custom connector"
echo "  Remote MCP server URL:  $GATEWAY_URL"
echo "  OAuth Client ID:        $CLIENT_ID   (under Advanced settings)"
echo "  OAuth Client Secret:    (leave empty)"
