#!/usr/bin/env bash
# Build and deploy the SAM stack.
#
# Usage: ./deploy.sh
#
# The deploy settings live here rather than in samconfig.toml because
# samconfig.toml is not tracked by git.
#
# Steps: unit tests, create the webhook secret if missing, build, deploy,
# then re-register the Telegram webhook so Telegram sends the current secret.
# The inbound function rejects updates that lack the secret, so the webhook
# step keeps the bot from going deaf after a deploy.
#
# Prerequisites:
# - SAM CLI installed
# - AWS CLI configured with the sms-assistant profile
# - Bot token stored in SSM: /sms-assistant/telegram-bot-token
#
# Environment overrides:
# - AWS_PROFILE, AWS_REGION, STACK_NAME, ENVIRONMENT, BEDROCK_MODEL_ID
# - ALLOWED_TELEGRAM_CHAT_IDS: comma-separated chats allowed to use the bot
# - SKIP_TESTS=1 to deploy without running the unit tests first
# - SKIP_WEBHOOK=1 to deploy without re-registering the Telegram webhook

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
STACK_NAME="${STACK_NAME:-sms-assistant}"
ENVIRONMENT="${ENVIRONMENT:-dev}"
BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-us.anthropic.claude-sonnet-4-6}"
# Only the owner's chat may use the bot. An empty value allows every chat.
ALLOWED_TELEGRAM_CHAT_IDS="${ALLOWED_TELEGRAM_CHAT_IDS-YOUR_CHAT_ID}"

# Always run from the repo root, whatever directory this was called from
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ "${SKIP_TESTS:-0}" = "1" ]; then
  echo "Skipping unit tests (SKIP_TESTS=1)."
else
  echo "Running unit tests..."
  PYTHONPATH=src python3 -m pytest tests/ -q
fi

PARAMETER_OVERRIDES=(
  "Environment=${ENVIRONMENT}"
  "BedrockModelId=${BEDROCK_MODEL_ID}"
  "AllowedTelegramChatIds=${ALLOWED_TELEGRAM_CHAT_IDS}"
  # --- Add extra parameter overrides below this line ---
)

# The template resolves the webhook secret at deploy time, so it must exist
# first. Safe to re-run: an existing secret is left alone.
# The setup scripts read the profile, region, and stack name from the environment.
export AWS_PROFILE="$PROFILE" AWS_REGION="$REGION" STACK_NAME
echo ""
"$REPO_ROOT/scripts/setup_webhook_secret.sh"

echo ""
echo "Building..."
sam build

echo ""
echo "Deploying stack $STACK_NAME to $REGION (environment: $ENVIRONMENT)..."
sam deploy \
  --stack-name "$STACK_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" \
  --resolve-s3 \
  --capabilities CAPABILITY_IAM \
  --no-confirm-changeset \
  --no-fail-on-empty-changeset \
  --parameter-overrides "${PARAMETER_OVERRIDES[@]}"

echo ""
echo "Deploy complete."

if [ "${SKIP_WEBHOOK:-0}" = "1" ]; then
  echo "Skipping Telegram webhook registration (SKIP_WEBHOOK=1)."
  echo "The bot rejects updates until ./scripts/setup_telegram_webhook.sh has run."
else
  echo ""
  "$REPO_ROOT/scripts/setup_telegram_webhook.sh"
fi
