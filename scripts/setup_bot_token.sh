#!/usr/bin/env bash
# Store the Telegram bot token in SSM Parameter Store.
#
# Usage: ./setup_bot_token.sh
#
# Run this ONCE, before the first deploy. The SAM template resolves
# /sms-assistant/telegram-bot-token at deploy time, so the deploy fails if the
# parameter does not exist yet.
#
# Get a token by messaging @BotFather on Telegram and creating a bot.
#
# Notes:
# - The parameter type is plain String, not SecureString: {{resolve:ssm:...}}
#   for Lambda environment variables cannot decrypt a SecureString. Same
#   reasoning as ./setup_webhook_secret.sh.
# - The token is read without echoing and is never printed.
# - An existing value is only replaced if you confirm.
#
# Prerequisites:
# - AWS CLI configured with the sms-assistant profile
#
# Environment overrides:
# - AWS_PROFILE, AWS_REGION

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
PARAM_NAME="/sms-assistant/telegram-bot-token"

OVERWRITE=""
if aws ssm get-parameter \
  --name "$PARAM_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null 2>&1; then
  echo "Parameter $PARAM_NAME already exists."
  read -r -p "Replace it with a new token? [y/N] " REPLY
  case "$REPLY" in
    y | Y | yes | YES) OVERWRITE="--overwrite" ;;
    *)
      echo "Left the existing token alone."
      exit 0
      ;;
  esac
fi

# -s keeps the token off the screen; the newline is ours because read ate it.
read -r -s -p "Telegram bot token (from @BotFather): " BOT_TOKEN
echo ""

# Loose shape check: BotFather tokens look like <digits>:<35-ish characters>.
if ! printf '%s' "$BOT_TOKEN" | grep -Eq '^[0-9]+:.{20,}$' \
  || [ "${#BOT_TOKEN}" -lt 30 ]; then
  echo "That does not look like a bot token (expected digits, a colon, then" >&2
  echo "at least 30 characters in total). Nothing was stored." >&2
  exit 1
fi

aws ssm put-parameter \
  --name "$PARAM_NAME" \
  --value "$BOT_TOKEN" \
  --type String \
  --description "Telegram bot token (from @BotFather)" \
  $OVERWRITE \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null

echo "Stored $PARAM_NAME"
echo "Next: ./scripts/deploy.sh"
