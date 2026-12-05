#!/usr/bin/env bash
# Create the heartbeat secret in SSM Parameter Store.
#
# Usage: ./setup_heartbeat_secret.sh
#
# Machines at home send this secret in the x-heartbeat-secret header when
# they check in. The SAM template resolves /sms-assistant/heartbeat-secret at
# deploy time, so the deploy fails if the parameter does not exist yet.
#
# Notes:
# - The parameter type is plain String, not SecureString: {{resolve:ssm:...}}
#   for Lambda environment variables cannot decrypt a SecureString.
# - If the parameter already exists it is left untouched, so re-running this
#   script will not break machines that already send the secret.
# - This script never prints the secret. To read it for a machine:
#   aws ssm get-parameter --name /sms-assistant/heartbeat-secret \
#     --query Parameter.Value --output text

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
PARAM_NAME="/sms-assistant/heartbeat-secret"

if aws ssm get-parameter \
  --name "$PARAM_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null 2>&1; then
  echo "Parameter $PARAM_NAME already exists — leaving it alone."
  exit 0
fi

SECRET=$(openssl rand -hex 24)

aws ssm put-parameter \
  --name "$PARAM_NAME" \
  --value "$SECRET" \
  --type String \
  --description "Heartbeat secret (x-heartbeat-secret header)" \
  --profile "$PROFILE" \
  --region "$REGION" >/dev/null

echo "Created $PARAM_NAME"
