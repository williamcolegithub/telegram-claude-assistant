# sms-assistant

A personal assistant bot. The owner chats with it over Telegram; text message is a
second channel. Three AWS Lambda functions run it: one for inbound text messages,
one for the Telegram webhook, and one that runs every minute. Conversations and user
data live in two DynamoDB tables. Replies come from Claude through the Bedrock
Converse interface. The every-minute function sends reminders.

## Reminders

Each reminder stores a `next_fire_at` time. The sender fires it when that time has
passed. There are three kinds: one-off (`remind_at`), daily at a local time
(`daily_at`, optionally on chosen days), and every N hours (`interval_hours`). All
times are US Eastern. Every-N-hours reminders stay quiet from 22:00 to 07:00
Eastern. A reminder that fails to send three times is parked with `status="failed"`.

### Nag until dismissed

A one-off or daily reminder can be set to `nag`. It then comes back every
`nag_interval_minutes` (default 5) until the user dismisses it. `nag_max` (default
12) caps the follow-ups, so a forgotten reminder cannot run all night. The first
send is written by Claude; the follow-ups use fixed text and cost nothing. Quiet
hours do not apply — the user picked the time. Dismissing a one-off deactivates it;
dismissing a daily one moves it to its next day. Snoozing pushes any reminder out by
N minutes. Every-N-hours reminders already repeat, so they cannot nag.

## Telegram security

The inbound function rejects any request that lacks the secret header Telegram sends
(`X-Telegram-Bot-Api-Secret-Token`). It answers only the chats on the allow list,
button presses included. The deploy script sets both up.

Reminders arrive with buttons. A nagging reminder gets Done and Snooze; an ordinary
one-off or daily reminder gets Snooze. Pressing one is handled directly, with no
model call. The webhook must be registered with `allowed_updates` naming
`callback_query`, which `scripts/setup_telegram_webhook.sh` does.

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

It runs the unit tests, creates the webhook secret if it does not exist, runs
`sam build` and `sam deploy`, then re-registers the Telegram webhook. The last step
matters: the bot rejects every update until Telegram is sending the current secret.

Overridable environment variables: `AWS_PROFILE` (default `sms-assistant`),
`AWS_REGION` (default `us-east-1`), `STACK_NAME` (default `sms-assistant`),
`ENVIRONMENT` (default `dev`), `BEDROCK_MODEL_ID` (default
`us.anthropic.claude-sonnet-4-6`), `ALLOWED_TELEGRAM_CHAT_IDS` (comma-separated;
empty allows every chat), `SKIP_TESTS=1` to skip the tests, and `SKIP_WEBHOOK=1` to
skip the webhook step.

## Setup scripts

- `scripts/deploy.sh` — build and deploy the stack (see above).
- `scripts/set_log_retention.sh` — set CloudWatch log retention on the three Lambda
  log groups. `RETENTION_DAYS` defaults to 30.
- `scripts/setup_phone_number.sh` — reference notes for requesting a toll-free
  number. It prints instructions; the work is done in the AWS Console.
- `scripts/setup_two_way_sms.sh` — link a verified phone number to the inbound
  topic so replies reach the Lambda. Takes the phone number identifier as its one
  argument.
- `scripts/setup_webhook_secret.sh` — create the webhook secret in the parameter
  store if it does not exist. The deploy script runs it. It never prints the secret.
- `scripts/setup_telegram_webhook.sh` — register the deployed webhook address and
  the secret with the Telegram API. The deploy script runs it.

## Read the logs

```
aws logs tail /aws/lambda/sms-assistant-<inbound|telegram-inbound|outbound>-dev \
  --profile sms-assistant --region us-east-1
```

## Secrets

The Telegram bot token lives in the parameter store at
`/sms-assistant/telegram-bot-token`. The webhook secret lives at
`/sms-assistant/telegram-webhook-secret`. Never commit credentials files. `.gitignore`
excludes `*.csv` and `.env`.
