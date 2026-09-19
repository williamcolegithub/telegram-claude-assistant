#!/usr/bin/env bash
# Link a verified phone number to the SNS topic for two-way SMS.
#
# Usage: ./setup_two_way_sms.sh <PHONE_NUMBER_ID>
#
# Prerequisites:
# - SAM stack deployed (provides SNS topic ARN)
# - Phone number verified and active

set -euo pipefail

PROFILE="${AWS_PROFILE:-sms-assistant}"
REGION="${AWS_REGION:-us-east-1}"
STACK_NAME="${STACK_NAME:-sms-assistant}"

PHONE_NUMBER_ID="${1:?Usage: $0 <PHONE_NUMBER_ID>}"

# Get SNS topic ARN from stack outputs
SNS_ARN=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='InboundSMSTopicArn'].OutputValue" \
  --output text \
  --profile "$PROFILE" \
  --region "$REGION")

echo "SNS Topic ARN: $SNS_ARN"
echo "Phone Number ID: $PHONE_NUMBER_ID"
echo ""
echo "Enabling two-way SMS..."

aws pinpoint-sms-voice-v2 update-phone-number \
  --phone-number-id "$PHONE_NUMBER_ID" \
  --two-way-enabled \
  --two-way-channel-arn "$SNS_ARN" \
  --profile "$PROFILE" \
  --region "$REGION"

echo "Two-way SMS enabled successfully."
