#!/usr/bin/env bash
# Reference script for requesting a toll-free phone number via AWS CLI.
# In practice, use the AWS Console for the verification form.
#
# Prerequisites:
# - AWS CLI configured with sms-voice permissions
# - End User Messaging SMS access in us-east-1
#
# Steps:
# 1. Request toll-free originator via Console:
#    End User Messaging SMS > Phone numbers > Request originator
#    - Country: US
#    - Type: Toll-free
#    - Capabilities: SMS
#    - Two-way: Yes
#
# 2. Complete toll-free verification form with:
#    - Use case description
#    - Opt-in mockup (how users consent to receive messages)
#    - Message samples
#
# 3. Wait for verification (up to 15 business days)
#
# 4. Note the Phone Number ID from the console for use in SAM deployment

echo "This is a reference script. Use the AWS Console to request a phone number."
echo "See comments in this file for step-by-step instructions."
