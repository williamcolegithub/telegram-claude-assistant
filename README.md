# telegram-claude-assistant

A personal assistant you talk to on Telegram. It runs serverless on AWS and thinks
with Claude through Amazon Bedrock. It remembers your lists, tasks and notes, and it
messages you first when a reminder is due.

The AWS stack, the tables and the parameter paths are named `sms-assistant` because
the first version answered text messages. The names stayed; Telegram is the channel
that works.

## What it does

- **Lists.** Create, read, rename and delete named lists. Items can be added or
  removed one at a time, so "add eggs" never overwrites the rest.
- **Tasks.** To-dos with an optional due date, priority and topic. Completing one
  keeps it as history instead of deleting it. `get_today` pulls overdue, due-today
  and high-priority tasks into one answer.
- **Notes.** Freeform facts tagged with a topic, retrievable by topic or keyword.
- **Profile.** Your name, preferences and goals, fed back into every system prompt.
- **Overview.** One call returns everything saved: profile, lists, tasks, notes and
  active reminders. Broad questions are answered from that, not from chat memory.
- **Reminders.** Three schedules: one-off at a date and time, daily at a local time
  (optionally only on chosen days), or every N hours. Each confirmation repeats the
  exact next fire time back to you.
- **Nag until dismissed.** A one-off or daily reminder can keep coming back until you
  say you did it. Telegram messages carry Done and Snooze buttons.
- **Briefings.** A recurring reminder can be marked as a briefing. It is written with
  your tasks, lists, notes and recent conversation in context instead of a one-liner.
- **Quiet hours.** Every-N-hours reminders stay silent from 22:00 to 07:00 US Eastern.

## An example conversation

Illustration, not a transcript.

```
you: remind me to take the trash out at 7:30 tonight, and keep bugging me until I do it
bot: Set. I'll ping you Saturday 2026-09-19 07:30 PM US Eastern, then every 5 minutes
     until you tell me it's done (up to 12 follow-ups).

     ...

bot: Trash night — bins out front before you settle in.   [Done] [Snooze 10 min]
bot: Still on: take the trash out                          [Done] [Snooze 10 min]
     (you tap Done: the button shows "Done", the buttons disappear, the nagging stops)

you: add batteries and paper towels to my hardware list
bot: Added. Hardware list is now: light bulbs, furnace filter, batteries, paper towels.
```

## How it works

```mermaid
flowchart TD
    TG[Telegram] -->|webhook POST| APIGW[API Gateway HTTP API]
    APIGW --> IN[Inbound Lambda]
    IN <-->|tool-use loop| BR[Bedrock: Claude]
    IN <--> DB[(DynamoDB: conversations + user data)]
    BR -.->|tool calls| DB
    EB[EventBridge: every minute] --> OUT[Sender Lambda]
    OUT -->|conditional claim| DB
    OUT -->|sendMessage| TG
```

Replies come from the Bedrock Converse API with a tool config attached. The inbound
handler runs the loop: Claude asks for a tool, the executor runs it against DynamoDB,
the result goes back, and the loop repeats until Claude stops asking, up to a fixed
round cap. Every reminder stores a `next_fire_at` instant, so the sender only has to
compare times rather than re-derive a schedule. Before it sends anything, the sender
writes the post-send state with a conditional write that requires `next_fire_at` to
still hold the value it read and the reminder to still be active; a run that loses
that race skips the reminder, so two overlapping minutes cannot double-send. Repeating
schedules advance from the slot that was due, not from the moment the message went
out, so a slow run never drifts the schedule forward. Done and Snooze presses are
applied directly in the webhook handler with no model call, which makes them instant
and free. The webhook rejects any update that does not carry Telegram's secret header,
then ignores any chat outside the allow list. The Telegram client never logs a request
URL, because the URL contains the bot token — transport errors are logged by exception
type only. Markdown from Claude is converted to Telegram's small HTML subset, and if
Telegram rejects the formatting with a 400 the same chunk is resent as plain text.

### Reminder details

All times are US Eastern. A one-off reminder deactivates after it fires; a daily one
moves to its next allowed day. Nagging repeats every `nag_interval_minutes` (default
5) up to `nag_max` follow-ups (default 12), so a forgotten reminder cannot run all
night. Only the first message of a nag cycle is written by Claude; the follow-ups use
fixed text and cost nothing. Quiet hours do not apply to nags — you picked the time.
Snoozing pushes a reminder out by N minutes and can re-arm a one-off that already
fired. A reminder that fails to send three times is parked with `status="failed"`.

### Health alerts

Each Lambda function has a CloudWatch alarm on its error count. One error in 15
minutes sends an alarm to an SNS topic, and the bot texts the owners on the allow
list. When the alarm clears, it texts "Back to normal". The handler for these texts
has no alarm of its own.

A machine at home can also report that it is alive. It posts to the heartbeat
address every few minutes with the shared secret. A scheduled check runs every 10
minutes. If a machine has been quiet for more than 45 minutes
(`HEARTBEAT_QUIET_MINUTES`), the bot texts once. When the machine checks in again,
the bot says so and says how long it was quiet.

The base address is the `HeartbeatUrl` stack output. The secret is in the parameter
store at `/sms-assistant/heartbeat-secret`. Names are lowercase letters, digits and
dashes, up to 40 characters. Example call from the machine:

```bash
curl -m 10 -s -X POST -H "x-heartbeat-secret: $HEARTBEAT_SECRET" "$HEARTBEAT_URL/my-mac"
```

## Set it up yourself

You need an AWS account, the AWS CLI with a configured profile, and the AWS SAM CLI.
The build needs Python 3.12 on your PATH, because that is the Lambda runtime; without
it the deploy script builds in a container, which needs Docker running. The tests run
on any Python 3.12 or newer.

1. **Enable Claude in Bedrock.** In the Amazon Bedrock console, in the region you will
   deploy to, request model access for the Claude model you want. The default is
   `us.anthropic.claude-sonnet-4-6`.
2. **Create the bot.** Message `@BotFather` on Telegram, send `/newbot`, answer its
   questions, and copy the token it gives you.
3. **Store the token.** Run `./scripts/setup_bot_token.sh`. It reads the token without
   echoing it and writes it to the parameter store at
   `/sms-assistant/telegram-bot-token`.
4. **Find your chat ID.** Send your new bot any message first. Then either open
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser and read
   `message.chat.id`, or message `@userinfobot` on Telegram, which replies with your
   numeric ID.
5. **Write your settings.** `cp .deploy.env.example .deploy.env` and put your chat ID
   in `ALLOWED_TELEGRAM_CHAT_IDS`. The file is git-ignored. The deploy refuses to run
   without it.
6. **Install the test dependencies.** `./scripts/setup_dev.sh` creates `.venv` and
   installs `requirements-dev.txt` into it.
7. **Deploy.** `./scripts/deploy.sh` runs the unit tests, creates the webhook secret
   if it does not exist, runs `sam build` and `sam deploy`, then re-registers the
   Telegram webhook. That last step matters: the bot rejects every update until
   Telegram is sending the current secret.
8. **Set log retention.** `./scripts/set_log_retention.sh` sets the three Lambda log
   groups to expire after 30 days. They never expire by default.
9. **Say hello.** Message your bot. If it answers, you are done.

Defaults: AWS profile `sms-assistant`, stack name `sms-assistant`, region
`us-east-1`, environment `dev`. Override any of them in `.deploy.env` or the
environment: `AWS_PROFILE`, `AWS_REGION`, `STACK_NAME`, `ENVIRONMENT`,
`BEDROCK_MODEL_ID`, `ALLOWED_TELEGRAM_CHAT_IDS`. `SKIP_TESTS=1` skips the tests and
`SKIP_WEBHOOK=1` skips the webhook step.

The text-message channel is optional and unfinished. It needs a phone number verified
by Amazon, which takes weeks. Telegram on its own is a complete setup.

If you do register a phone number, a fourth function watches the carrier review for
you. Amazon publishes a "Registration Status Change" event; the function turns each
one into a Telegram message to the chats on your allow list, with the reviewer's
reasons when a registration is denied.

A fifth function texts you when a store adds new products. Set
`RELEASE_WATCH_SITEMAPS` in `.deploy.env` to one or more sitemap URLs, separated by
commas. Every ten minutes the function reads each sitemap and messages your allow
list with any page that was not there before, grouped by store section. The first
run only records what is already listed.

The same setting also takes a store's Atom feed, such as a Shopify collection feed
(`https://shop.example.com/collections/new-releases.atom`). Use it when a store lists
product pages in its sitemap days before it releases them. Each feed keeps its own
memory, apart from the sitemap's.

It also takes a Squarespace shop page, such as the store's home page
(`https://shop.example.com/`). The watcher texts when a product first shows on that
page, and again the first time a product shown as sold out can be bought.

If the watcher can't read an address for six runs in a row, about an hour, it texts
you once. It stays quiet while the address keeps failing, and texts once more when it
can read the address again.

### The scripts

- `scripts/setup_dev.sh` — create `.venv` and install `requirements-dev.txt`.
- `scripts/setup_bot_token.sh` — store the bot token in the parameter store. Asks
  before overwriting an existing one. Never prints it.
- `scripts/setup_webhook_secret.sh` — create the webhook secret if it does not exist.
  The deploy script runs it. It never prints the secret.
- `scripts/setup_heartbeat_secret.sh` — create the heartbeat secret if it does not
  exist. The deploy script runs it. It never prints the secret.
- `scripts/deploy.sh` — test, build, deploy, re-register the webhook.
- `scripts/setup_telegram_webhook.sh` — register the deployed address and the secret
  with Telegram. The deploy script runs it.
- `scripts/set_log_retention.sh` — set CloudWatch retention on the Lambda log groups. `RETENTION_DAYS` defaults to 30.
- `scripts/setup_phone_number.sh` — reference notes for requesting a toll-free number.
  It only prints instructions; the work happens in the AWS Console.
- `scripts/setup_two_way_sms.sh` — link a verified phone number to the inbound topic.
  Takes the phone number identifier as its one argument.

## Security notes

The webhook has two gates. Telegram is registered with a secret token and sends it
back in the `X-Telegram-Bot-Api-Secret-Token` header on every update; a request
without a matching header gets a 403, and the check fails closed when the secret is
not configured. Past that, the handler answers only chats on the allow list, button
presses included.

The bot token and the webhook secret live in AWS Systems Manager Parameter Store, at
`/sms-assistant/telegram-bot-token` and `/sms-assistant/telegram-webhook-secret`. Both
are plain `String` parameters rather than `SecureString`, because the template
resolves them into Lambda environment variables with `{{resolve:ssm:...}}`, which
cannot decrypt a `SecureString`. Nothing prints either value.

Logs record the first 50 characters of each inbound message and each reply, which is
why `set_log_retention.sh` exists: run it and the logs expire after 30 days instead of
never. `.gitignore` excludes `.env`, `.deploy.env` and `*.csv`, so credentials files
and your chat ID stay out of the repository.

This is a single-owner design. One person, one allow list, one shared conversation
history per user identifier. It is not multi-tenant and should not be treated as if it
were.

## Cost

At personal scale the infrastructure is cheap but not free. Lambda, DynamoDB
on-demand, the HTTP API and EventBridge all bill by usage, and a single user generates
very little of it. The one constant is the sender: it runs every minute, which is
roughly 43,000 invocations a month whether or not any reminder is due. Most runs do
nothing and finish fast.

The real variable cost is the Claude calls through Bedrock, billed per token. Every
message you send costs one call plus one more per tool round, and every non-nag
reminder costs a call to write its text. Nag follow-ups use fixed text and cost
nothing. Check current Bedrock pricing for your model and region before you leave this
running.

## Development

Run the tests:

```
PYTHONPATH=src .venv/bin/python -m pytest tests/ -q
```

Layout:

- `scripts/` — setup scripts and the deploy script.
- `src/` — Lambda source, deployed as one package.
  - `src/handlers/` — the Lambda entry points.
  - `src/services/` — clients for DynamoDB, Bedrock, text messaging, and Telegram.
  - `src/tools/` — tool definitions and the executor Claude calls through.
  - `src/prompts/` — system prompt builders.
  - `src/utils/` — the clock and reminder schedule maths, conversation trimming, and
    message parsing and formatting.
- `tests/unit/` — unit tests.
- `template.yaml` — the Serverless Application Model template for the whole stack.
- `requirements-dev.txt` — test dependencies. `src/requirements.txt` is what ships.

Read the logs:

```
aws logs tail /aws/lambda/sms-assistant-<inbound|telegram-inbound|outbound>-dev \
  --profile sms-assistant --region us-east-1
```

## Limits and ideas

- The reminder engine is hardwired to one time zone, US Eastern. There is no per-user
  time zone.
- One owner. The allow list is the whole access model.
- The text-message channel is unfinished and needs a verified phone number.
- Text only. No voice notes, no photos.

## License

No license has been chosen yet.
