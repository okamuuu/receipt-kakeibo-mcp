#!/usr/bin/env bash
# Create a test user in the HelloGateway user pool, with a permanent password.
#
# Usage: EMAIL=you@example.com scripts/create-test-user.sh
# The password is asked for without echoing it, so it stays out of the shell history.
set -euo pipefail

: "${EMAIL:?Set EMAIL to the address to sign in with}"
STACK="${STACK:-HelloGateway}"

USER_POOL_ID=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue" --output text)
echo "User pool: $USER_POOL_ID"

read -r -s -p "Password (8+ chars, upper, lower, number, symbol): " PASSWORD
echo

# Safe to run again: an existing user only gets the new password
if aws cognito-idp admin-get-user --user-pool-id "$USER_POOL_ID" --username "$EMAIL" \
  > /dev/null 2>&1; then
  echo "User already exists; setting the password only"
else
  aws cognito-idp admin-create-user --user-pool-id "$USER_POOL_ID" --username "$EMAIL" \
    --user-attributes Name=email,Value="$EMAIL" Name=email_verified,Value=true \
    --message-action SUPPRESS > /dev/null
fi

aws cognito-idp admin-set-user-password --user-pool-id "$USER_POOL_ID" --username "$EMAIL" \
  --password "$PASSWORD" --permanent

echo "Ready: $EMAIL"
