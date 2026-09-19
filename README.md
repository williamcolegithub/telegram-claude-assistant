# sms-assistant

A personal assistant bot. The owner chats with it over Telegram; text message is a
second channel. Three AWS Lambda functions run it: one for inbound text messages,
one for the Telegram webhook, and one on an hourly schedule. Conversations and user
data live in two DynamoDB tables. Replies come from Claude through the Bedrock
Converse interface. The scheduled function sends reminders.

## Layout

- `scripts/` — one-time setup scripts and the deploy script.
- `src/` — Lambda source, deployed as one package.
  - `src/handlers/` — the three Lambda entry points.
  - `src/services/` — clients for DynamoDB, Bedrock, text messaging, and Telegram.
  - `src/tools/` — tool definitions and the executor Claude calls through.
  - `src/prompts/` — system prompt builders.
  - `src/utils/` — clock, conversation trimming, and message parsing.
- `tests/unit/` — unit tests.
- `template.yaml` — the Serverless Application Model template for the whole stack.

## Run the tests

```
PYTHONPATH=src python3 -m pytest tests/ -q
```

## Deploy

```
./scripts/deploy.sh
```

It runs the unit tests, runs `sam build`, runs `sam deploy`, then prints the
Telegram webhook address from the stack outputs.

Overridable environment variables: `AWS_PROFILE` (default `sms-assistant`),
`AWS_REGION` (default `us-east-1`), `STACK_NAME` (default `sms-assistant`),
`ENVIRONMENT` (default `dev`), `BEDROCK_MODEL_ID` (default
`us.anthropic.claude-sonnet-4-6`), and `SKIP_TESTS=1` to skip the tests.

## Setup scripts

- `scripts/deploy.sh` — build and deploy the stack (see above).
- `scripts/set_log_retention.sh` — set CloudWatch log retention on the three Lambda
  log groups. `RETENTION_DAYS` defaults to 30.
- `scripts/setup_phone_number.sh` — reference notes for requesting a toll-free
  number. It prints instructions; the work is done in the AWS Console.
- `scripts/setup_two_way_sms.sh` — link a verified phone number to the inbound
  topic so replies reach the Lambda. Takes the phone number identifier as its one
  argument.
- `scripts/setup_telegram_webhook.sh` — register the deployed webhook address with
  the Telegram API.

## Read the logs

```
aws logs tail /aws/lambda/sms-assistant-<inbound|telegram-inbound|outbound>-dev \
  --profile sms-assistant --region us-east-1
```

## Secrets

The Telegram bot token lives in the parameter store at
`/sms-assistant/telegram-bot-token`. Never commit credentials files. `.gitignore`
excludes `*.csv` and `.env`.
