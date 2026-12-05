#!/usr/bin/env bash
# Build and deploy the SAM stack.
#
# Usage: ./deploy.sh
#
# The deploy settings live here rather than in samconfig.toml because
# samconfig.toml is not tracked by git.
#
# Steps: unit tests, create the webhook and heartbeat secrets if missing
# (setup_webhook_secret.sh, setup_heartbeat_secret.sh), build, deploy,
# then re-register the Telegram webhook so Telegram sends the current secret.
# The inbound function rejects updates that lack the secret, so the webhook
# step keeps the bot from going deaf after a deploy.
#
# Prerequisites:
# - SAM CLI installed
# - AWS CLI configured with the sms-assistant profile
# - Bot token stored in SSM: ./setup_bot_token.sh
# - Your own settings in .deploy.env (copy .deploy.env.example)
#
# Settings come from .deploy.env in the repo root if that file exists, then
# from the environment, then from the defaults below. .deploy.env is not
# tracked by git, so personal values never end up in the repository.
#
# Environment overrides:
# - AWS_PROFILE, AWS_REGION, STACK_NAME, ENVIRONMENT, BEDROCK_MODEL_ID
# - ALLOWED_TELEGRAM_CHAT_IDS: comma-separated chats allowed to use the bot.
#   Required — there is no default.
# - RELEASE_WATCH_SITEMAPS: comma-separated store sitemap URLs to watch for
#   new pages. Optional — empty watches nothing.
# - SKIP_TESTS=1 to deploy without running the unit tests first
# - SKIP_WEBHOOK=1 to deploy without re-registering the Telegram webhook

set -euo pipefail

# Always run from the repo root, whatever directory this was called from
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Optional, git-ignored local settings. Simple KEY=value lines.
if [ -f "$REPO_ROOT/.deploy.env" ]; then
  echo "Loading settings from .deploy.env"
  set -a
  # shellcheck disable=SC1091
  source "$REPO_ROOT/.deploy.env"
  set +a
fi

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
STACK_NAME="${STACK_NAME:-sms-assistant}"
ENVIRONMENT="${ENVIRONMENT:-dev}"
BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-us.anthropic.claude-sonnet-4-6}"

# No default: the allow list decides who may spend your Bedrock budget, so it
# has to be a deliberate choice. Set but empty is allowed, with a warning.
if [ -z "${ALLOWED_TELEGRAM_CHAT_IDS+x}" ]; then
  echo "ALLOWED_TELEGRAM_CHAT_IDS is not set, so the deploy stopped here." >&2
  echo "" >&2
  echo "It is the comma-separated list of Telegram chat IDs allowed to talk to" >&2
  echo "your bot. Everything else is ignored." >&2
  echo "" >&2
  echo "To find your chat ID: send your bot a message, then open" >&2
  echo "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates and read" >&2
  echo "message.chat.id. Or message @userinfobot on Telegram, which replies" >&2
  echo "with your ID." >&2
  echo "" >&2
  echo "Put it in .deploy.env (copy .deploy.env.example) or set it in the" >&2
  echo "environment, then run this script again." >&2
  exit 1
fi

if [ -z "$ALLOWED_TELEGRAM_CHAT_IDS" ]; then
  echo ""
  echo "WARNING: ALLOWED_TELEGRAM_CHAT_IDS is empty."
  echo "WARNING: EVERY Telegram user who finds your bot can use it, and every"
  echo "WARNING: reply is a Bedrock call billed to your AWS account."
  echo ""
fi

# Prefer the project virtualenv; fall back to whatever python3 is on PATH.
if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  PYTHON="$REPO_ROOT/.venv/bin/python"
else
  PYTHON="python3"
fi

if [ "${SKIP_TESTS:-0}" = "1" ]; then
  echo "Skipping unit tests (SKIP_TESTS=1)."
else
  if ! PYTHONPATH=src "$PYTHON" -c "import pytest, boto3, moto" >/dev/null 2>&1; then
    echo "The test dependencies are missing — run ./scripts/setup_dev.sh" >&2
    exit 1
  fi
  echo "Running unit tests with $PYTHON..."
  PYTHONPATH=src "$PYTHON" -m pytest tests/ -q
fi

PARAMETER_OVERRIDES=(
  "Environment=${ENVIRONMENT}"
  "BedrockModelId=${BEDROCK_MODEL_ID}"
  "AllowedTelegramChatIds=${ALLOWED_TELEGRAM_CHAT_IDS}"
  "ReleaseWatchSitemaps=${RELEASE_WATCH_SITEMAPS:-}"
  # --- Add extra parameter overrides below this line ---
)

# The template resolves the webhook and heartbeat secrets at deploy time, so they
# must exist first. Safe to re-run: an existing secret is left alone.
# The setup scripts read the profile, region, and stack name from the environment.
export AWS_PROFILE="$PROFILE" AWS_REGION="$REGION" STACK_NAME
echo ""
"$REPO_ROOT/scripts/setup_webhook_secret.sh"
"$REPO_ROOT/scripts/setup_heartbeat_secret.sh"

# sam build needs the Lambda runtime's Python (3.12) on PATH. Without it,
# build inside the official Lambda container instead, which needs Docker.
BUILD_ARGS=()
if ! command -v python3.12 >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    echo ""
    echo "python3.12 is not on PATH, so the build will run in a container."
    BUILD_ARGS+=(--use-container)
  else
    echo "sam build needs python3.12 on PATH, or Docker running." >&2
    echo "Install one: 'uv python install 3.12' or 'brew install python@3.12'." >&2
    exit 1
  fi
fi

echo ""
echo "Building..."
# The ${arr[@]+...} form keeps an empty array safe under 'set -u' on bash 3.2
sam build ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"}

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
