#!/usr/bin/env bash
# Register the Telegram Bot webhook URL with the Telegram API.
#
# Usage: ./setup_telegram_webhook.sh
#
# Prerequisites:
# - SAM stack deployed (provides webhook URL)
# - Bot token stored in SSM: /sms-assistant/telegram-bot-token

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
STACK_NAME="${STACK_NAME:-sms-assistant}"

# Get webhook URL from stack outputs
WEBHOOK_URL=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='TelegramWebhookUrl'].OutputValue" \
  --output text \
  --profile "$PROFILE" \
  --region "$REGION")

# Get bot token from SSM
BOT_TOKEN=$(aws ssm get-parameter \
  --name /sms-assistant/telegram-bot-token \
  --with-decryption \
  --query "Parameter.Value" \
  --output text \
  --profile "$PROFILE" \
  --region "$REGION")

echo "Webhook URL: $WEBHOOK_URL"
echo ""
echo "Registering webhook with Telegram..."

RESPONSE=$(curl -s "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
  -d "url=${WEBHOOK_URL}")

echo "Telegram response: $RESPONSE"

# Verify
echo ""
echo "Verifying webhook info..."
curl -s "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo" | python3 -m json.tool
