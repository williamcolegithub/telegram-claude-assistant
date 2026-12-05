#!/usr/bin/env bash
# Set CloudWatch log retention for the Lambda log groups.
#
# Usage: ./set_log_retention.sh
#
# Lambda log groups never expire by default, and the logs contain the first 50
# characters of private messages. This sets them to expire after 30 days.
#
# This is a script rather than AWS::Logs::LogGroup resources in template.yaml
# because Lambda already created the log groups. Declaring them in the template
# would make the deploy fail with an "already exists" error.
#
# Prerequisites:
# - AWS CLI configured with the sms-assistant profile
# - Stack deployed at least once (so the log groups exist)
#
# Environment overrides:
# - AWS_PROFILE, AWS_REGION, ENVIRONMENT, RETENTION_DAYS

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
ENVIRONMENT="${ENVIRONMENT:-dev}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"

LOG_GROUPS=(
  "/aws/lambda/sms-assistant-inbound-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-telegram-inbound-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-outbound-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-registration-status-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-release-watch-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-health-alarm-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-heartbeat-${ENVIRONMENT}"
  "/aws/lambda/sms-assistant-heartbeat-check-${ENVIRONMENT}"
)

for LOG_GROUP in "${LOG_GROUPS[@]}"; do
  # Lambda only creates a log group on the function's first run. Create a
  # missing one now so its logs expire from the start; Lambda will reuse it.
  EXISTING=$(aws logs describe-log-groups \
    --log-group-name-prefix "$LOG_GROUP" \
    --query "logGroups[?logGroupName=='${LOG_GROUP}'].logGroupName" \
    --output text \
    --profile "$PROFILE" \
    --region "$REGION")
  if [ -z "$EXISTING" ]; then
    echo "Creating log group (function has not run yet): $LOG_GROUP"
    aws logs create-log-group \
      --log-group-name "$LOG_GROUP" \
      --profile "$PROFILE" \
      --region "$REGION"
  fi

  echo "Setting retention to ${RETENTION_DAYS} days: $LOG_GROUP"
  aws logs put-retention-policy \
    --log-group-name "$LOG_GROUP" \
    --retention-in-days "$RETENTION_DAYS" \
    --profile "$PROFILE" \
    --region "$REGION"
done

echo ""
echo "Retention set on ${#LOG_GROUPS[@]} log groups."
