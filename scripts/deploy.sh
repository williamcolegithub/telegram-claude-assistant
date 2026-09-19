#!/usr/bin/env bash
# Build and deploy the SAM stack.
#
# Usage: ./deploy.sh
#
# The deploy settings live here rather than in samconfig.toml because
# samconfig.toml is not tracked by git.
#
# Prerequisites:
# - SAM CLI installed
# - AWS CLI configured with the sms-assistant profile
# - Bot token stored in SSM: /sms-assistant/telegram-bot-token
#
# Environment overrides:
# - AWS_PROFILE, AWS_REGION, STACK_NAME, ENVIRONMENT, BEDROCK_MODEL_ID
# - SKIP_TESTS=1 to deploy without running the unit tests first

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
STACK_NAME="${STACK_NAME:-sms-assistant}"
ENVIRONMENT="${ENVIRONMENT:-dev}"
BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-us.anthropic.claude-sonnet-4-6}"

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
  # --- Add extra parameter overrides below this line ---
)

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

# Show the webhook URL so it can be re-registered if it changed
WEBHOOK_URL=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='TelegramWebhookUrl'].OutputValue" \
  --output text \
  --profile "$PROFILE" \
  --region "$REGION")

echo ""
echo "Deploy complete."
echo "Telegram webhook URL: $WEBHOOK_URL"
