#!/usr/bin/env bash
# Create the Telegram webhook secret token in SSM Parameter Store.
#
# Usage: ./setup_webhook_secret.sh
#
# Run this ONCE, before the first deploy that includes the webhook secret
# check. The SAM template resolves /sms-assistant/telegram-webhook-secret at
# deploy time, so the deploy fails if the parameter does not exist yet.
#
# Notes:
# - The parameter type is plain String, not SecureString: {{resolve:ssm:...}}
#   for Lambda environment variables cannot decrypt a SecureString.
# - If the parameter already exists it is left untouched, so re-running this
#   script will not break an already-registered webhook.
# - This script never prints the secret.

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
PARAM_NAME="/sms-assistant/telegram-webhook-secret"

if aws ssm get-parameter \
  --name "$PARAM_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null 2>&1; then
  echo "Parameter $PARAM_NAME already exists — leaving it alone."
  exit 0
fi

# Telegram allows A-Z a-z 0-9 _ - in the secret token, 1-256 characters.
SECRET=$(openssl rand -hex 24)

aws ssm put-parameter \
  --name "$PARAM_NAME" \
  --value "$SECRET" \
  --type String \
  --description "Telegram webhook secret token (X-Telegram-Bot-Api-Secret-Token)" \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null

echo "Created $PARAM_NAME"
echo "Next: deploy the stack, then run ./setup_telegram_webhook.sh"
