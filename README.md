# Kree

Kree relays messages between a WhatsApp group and a Telegram bot.

When someone writes in the WhatsApp group, the self-hosted [OpenWA](https://github.com/rmyndharis/OpenWA)
gateway POSTs it to Kree. Kree sends it (text, images, video, audio, voice notes and documents) to the Telegram bot right away, using your own Telegram user
account (via [Telethon](https://github.com/LonamiWebs/Telethon)). Whenever the bot sends a message or a file,
Kree posts it to the WhatsApp group right away.

Kree never sleeps, retries or batches. It forwards every message as soon as it arrives, in both
directions; WhatsApp → bot relays run one at a time, in arrival order. It is stateless, runs only
as a Docker container, has no UI, and takes all of its configuration from environment variables.

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Message handling](#message-handling)
- [Media](#media)
- [HTTP endpoints](#http-endpoints)
- [Security notes](#security-notes)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [License](#license)

## How it works

```mermaid
flowchart LR
    WA[WhatsApp group] --> OW[OpenWA]
    OW -- "POST /webhook/openwa" --> K[Kree]
    K -- "send_message (your user account)" --> BOT[Telegram bot]
    BOT -- "NewMessage event" --> K
    K -- "POST /api/sessions/{id}/messages/send-text" --> OW
    OW --> WA
```

- **WhatsApp → Telegram.** OpenWA delivers a `message.received` webhook. Kree checks the secret and
  runs the filters. It acknowledges the webhook with `200` first and then sends the message to the
  bot. Relays run one at a time, in the order the messages arrived.
- **Telegram → WhatsApp.** Each incoming message from the bot fires a Telethon event. Kree formats
  the text for WhatsApp and calls the OpenWA send API immediately. This includes messages the bot
  sends without being asked.

## Requirements

- Docker (images for `linux/amd64` and `linux/arm64`)
- A running OpenWA gateway with a connected WhatsApp session, and an OpenWA API key
- OpenWA ≥ 0.24.0 (received-media download; earlier versions can't return WhatsApp media, see OpenWA issue #1739)
- A Telegram account, plus an `api_id` and `api_hash` from <https://my.telegram.org>

## Quick start

### 1. Create the Telegram session (once)

```bash
docker run -it --rm \
  -e KREE_TG_API_ID=123456 -e KREE_TG_API_HASH=abcdef... \
  [-e KREE_TG_PHONE=972501234567 -e KREE_TG_2FA_PASSWORD=...] \
  techblog/kree login
```

`login` uses the phone number and 2FA password from the environment when they are set, and asks
for anything missing. You always type the login code yourself. It then prints a **session string**
and exits. Put that string in `KREE_TG_SESSION`.

The session string is a full login to your Telegram account. Treat it like a password.

### 2. Configure

```bash
cp .env.example .env   # fill in the values; every variable is documented there
```

### 3. Run

```bash
docker compose up -d
docker compose logs -f kree
```

`run` is the default command, and it never prompts. If `KREE_TG_SESSION` is missing, invalid or
not authorized, or the bot can't be resolved, Kree exits with an error. Telethon reconnects on its
own after short drops. If it gives up, Kree exits and Docker's restart policy starts it again.

### 4. Point OpenWA at Kree

Create a webhook on your OpenWA session for the `message.received` event. Use the same secret as
`KREE_WEBHOOK_SECRET`:

```bash
curl -X POST "$OPENWA_URL/api/sessions/$SESSION_ID/webhooks" \
  -H "X-API-Key: $OPENWA_API_KEY" -H "Content-Type: application/json" \
  -d '{"url": "http://kree:8080/webhook/openwa", "events": ["message.received"], "secret": "<KREE_WEBHOOK_SECRET>"}'
```

OpenWA signs every delivery with `X-OpenWA-Signature: sha256=<HMAC of the body>`, and Kree checks
that signature. The URL `http://kree:8080/...` works when both containers are on the same Docker
network. OpenWA's SSRF guard may reject private addresses unless the host is listed in
`SSRF_ALLOWED_HOSTS`.

## Configuration

Kree reads only environment variables. It never reads a config file, and `env_file:` in compose is
just a convenient way to pass them in. If anything is missing or invalid at startup, Kree prints a
single error that lists every problem variable.

| Env var | Required | Default | Description |
|---|---|---|---|
| **OpenWA** | | | |
| `KREE_OPENWA_URL` | ✓ | | Base URL of the OpenWA gateway, without `/api` |
| `KREE_OPENWA_INSTANCE_ID` | ✓ | | OpenWA session id (the full UUID from `GET /api/sessions`) |
| `KREE_OPENWA_API_KEY` | ✓ | | OpenWA API key, sent as `X-API-Key` (secret) |
| `KREE_WEBHOOK_SECRET` | | | Webhook secret. Strongly recommended; see [Security notes](#security-notes) |
| `KREE_WEBHOOK_PATH` | | `/webhook/openwa` | Path of the inbound webhook |
| **WhatsApp** | | | |
| `KREE_WA_GROUP_IDS` | ✓ | | Comma-separated allowlist of group ids (`…@g.us`) |
| `KREE_WA_DEFAULT_GROUP_ID` | | first of `KREE_WA_GROUP_IDS` | Where bot messages go before any group has written. Must be one of `KREE_WA_GROUP_IDS` |
| `KREE_WA_ALLOWED_SENDERS` | | everyone | Comma-separated sender ids allowed to use the bot |
| `KREE_TRIGGER_PREFIX` | | empty | If set (e.g. `!i `), only messages that start with this prefix are forwarded, and the prefix is removed. Empty forwards every message |
| `KREE_REPLY_PREFIX` | | `🤖 ` | Added to every bot message. It is also the loop guard |
| `KREE_WA_MAX_CHARS` | | `4000` | Longer bot messages are split into several WhatsApp messages |
| `KREE_MEDIA_MAX_BYTES` | | `16777216` | Largest file Kree relays, in either direction (16 MiB). Must be at least 1 |
| **Telegram** | | | |
| `KREE_TG_API_ID` | ✓ | | From my.telegram.org |
| `KREE_TG_API_HASH` | ✓ | | From my.telegram.org (secret) |
| `KREE_TG_SESSION` | ✓ (`run`) | | Telethon StringSession from `login` (secret) |
| `KREE_TG_BOT_USERNAME` | ✓ | | The bot's username, without `@` (e.g. `instinct_telegram_bot`) |
| `KREE_TG_PHONE` | | | `login` only |
| `KREE_TG_2FA_PASSWORD` | | | `login` only (secret) |
| `KREE_TG_FORWARD_EDITS` | | `false` | Forward edits of bot messages as new WhatsApp messages |
| `KREE_TG_IGNORE_PATTERNS` | | | Regexes for bot messages to drop (e.g. `^⏳`). Comma-separated, or a JSON array such as `["^⏳", "a{1,3}"]` when a pattern contains a comma. Only the first 512 characters of a message are checked |
| `KREE_TG_PROXY` | | | Proxy for Telegram: `socks5://`, `socks4://` or `http://[user:pass@]host:port` |
| **Runtime** | | | |
| `KREE_HTTP_PORT` | | `8080` | HTTP port |
| `KREE_LOG_LEVEL` | | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

## Message handling

### WhatsApp → Telegram filters

A message is forwarded only if it passes every check below, in this order. When a message is
dropped, the webhook still returns `200`.

1. It is a `message.received` event.
2. The chat is in `KREE_WA_GROUP_IDS`.
3. It is not `fromMe`, and it doesn't start with `KREE_REPLY_PREFIX`. This is the loop guard.
4. If `KREE_WA_ALLOWED_SENDERS` is set, the sender is in it.
5. If `KREE_TRIGGER_PREFIX` is set, the message starts with it. The prefix is removed.
6. The text is not empty after trimming, or the message is a supported media kind (see [Media](#media)).

Kree also remembers the ids of the last 1000 WhatsApp messages, so a repeated webhook delivery is
dropped. If the Telegram send fails (disconnected, FloodWait or any other error), Kree logs it,
returns `200`, and posts `🤖 ⚠️ could not reach Instinct` to the group. It does not sleep or retry.

### Telegram → WhatsApp formatting

- Bold, italic, strikethrough, inline code and code blocks become WhatsApp's `*bold*`, `_italic_`,
  `~strike~`, `` `code` `` and ```` ``` ````. Other formatting is dropped.
- Text links are written as `text (url)`.
- Messages with buttons get an extra line listing the labels: `Options: [A] [B]`.
- Long messages are split on paragraphs, then lines, then words. A code block that gets split is
  closed and reopened, so each part renders correctly. Every part starts with `KREE_REPLY_PREFIX`.
- Bot messages are relayed in the order the bot sent them.
- Media is relayed as a file; see [Media](#media).

## Media

Kree relays files in both directions, one file per message.

| Kind | WhatsApp → Telegram | Telegram → WhatsApp |
|---|---|---|
| Image | sent as a photo (as a document if over 10 MiB) | sent as an image |
| Video | sent as a video | sent as a video (also video notes and GIFs) |
| Audio | sent as an audio file | sent as audio |
| Voice note | sent as a voice note | sent as a voice note (`ptt`, `audio/ogg; codecs=opus`) |
| Document | sent as a file | sent as a document |

Stickers and every other kind are not relayed as files. Their text, if any, is still relayed.

- **Captions.** WhatsApp → Telegram: the message text (after the trigger prefix is removed) is the
  caption. Telegram → WhatsApp: the bot's text, with `KREE_REPLY_PREFIX`, is the caption when it
  fits in 1024 characters. Otherwise, and always for audio and voice notes (WhatsApp doesn't show a
  caption on them), the text is sent as a separate message after the file.
- **Size cap.** Files larger than `KREE_MEDIA_MAX_BYTES` are not relayed. Kree posts a notice to the
  group instead. Each file transfer to or from OpenWA must also finish within 120 seconds in total,
  or it counts as failed.
- **Notices.** Every notice starts with `KREE_REPLY_PREFIX`:
  - `⚠️ file too large to relay (<n> MB)`: a WhatsApp file is over the cap.
  - `⚠️ could not fetch media`: Kree couldn't download the file from OpenWA, or its inline data was
    invalid, or OpenWA didn't report the size and the download was stopped at the cap.
  - `⚠️ bot sent a file too large to relay (<name>, <n> MB)`: a bot file is over the cap (checked
    after the download when Telegram doesn't report the size).
  - `⚠️ could not relay media from Instinct`: the bot's file couldn't be downloaded or sent to OpenWA.
  - `⚠️ could not reach Instinct`: the send to Telegram failed.

  When a notice replaces a file, the accompanying text is still relayed.
- **Order.** The webhook is acknowledged before the send, and WhatsApp relays run one at a time in
  arrival order, so a large file doesn't reorder the messages behind it. Each call is attempted once.
- **Not relayed.** Edits of bot messages are text only, and a bot message that is only a link
  preview is relayed as text.

### Routing

- Bot messages go to the WhatsApp group that most recently wrote to the bot. Before that, they go
  to `KREE_WA_DEFAULT_GROUP_ID` or the first id in `KREE_WA_GROUP_IDS`.
- If a bot message is a Telegram reply to a message that Kree relayed, Kree quotes the original
  WhatsApp message.
- All of this state is kept in memory only, and it is lost on restart.

## HTTP endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/webhook/openwa` (`KREE_WEBHOOK_PATH`) | Receives messages from OpenWA |
| `GET` | `/healthz` | `200 {"status":"ok"}` when Telegram is connected and authorized and the bot is resolved. Otherwise `503` with a reason |

These are the only routes. `/docs`, `/redoc` and `/openapi.json` are turned off. The image's
`HEALTHCHECK` calls `/healthz`.

## Security notes

- **Webhook authentication.** When `KREE_WEBHOOK_SECRET` is set, each request must carry one of:
  - a valid `X-OpenWA-Signature` (an HMAC-SHA256 of the body, keyed with the secret),
  - `?token=<secret>` in the URL,
  - an `X-Kree-Token: <secret>` header.

  Anything else gets `401`. If the secret is not set, Kree logs a warning at startup and accepts
  every request.
- **Secrets.** The session string, API hash, API key and webhook secret are masked in the settings
  repr, and they never appear in logs. HTTP access logs are turned off because the webhook URL may
  include `?token=`.
- **Logs.** Message text is logged only at `DEBUG`. At `INFO`, each relayed message logs its
  direction, ids, chat, length and result.
- **Container.** The container runs as a non-root user (uid 10001) and has no volumes. Nothing is
  written to disk.
- **Exposure.** Keep Kree on an internal Docker network that only OpenWA can reach. Don't publish
  port 8080 to the internet. The shipped compose file publishes no port, and it runs the container
  read-only, with no capabilities and with `no-new-privileges`.
- **Prefer the HMAC signature.** Use the signature, or the `X-Kree-Token` header, rather than
  `?token=`. A token in the URL is stored in OpenWA's webhook config and in any proxy logs.
- **Replays.** A signed delivery that is captured can be replayed after a restart, or after 1000
  newer messages, because the duplicate check is in memory only. Keep the webhook traffic on a
  private network or behind TLS.
- **Body size.** Webhook bodies over 2 MiB are rejected with `413` before authentication.
- **Trust model.** With `KREE_WA_ALLOWED_SENDERS` empty, any member of an allowed group can make
  your Telegram account send text and files to the bot.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `KREE_TG_SESSION is not authorized` | The session was revoked (e.g. under Telegram → Devices). Run `login` again |
| `cannot resolve bot @…` | Check `KREE_TG_BOT_USERNAME`. Start a chat with the bot once from your account |
| Webhook returns `401` | The OpenWA webhook secret doesn't match `KREE_WEBHOOK_SECRET`, or the token is missing |
| Nothing is forwarded | If `KREE_TRIGGER_PREFIX` is set, the message needs that prefix. The group id must be in `KREE_WA_GROUP_IDS`, and the message must not be `fromMe`. Set `KREE_LOG_LEVEL=DEBUG` to see why messages are dropped |
| `⚠️ could not fetch media` for WhatsApp files | OpenWA is older than 0.24.0, or the file is gone from the session |
| `openwa send failed: status=409` | The OpenWA session is not `ready` |
| `openwa send failed` with a quote | OpenWA fails the send when it can't resolve the quoted message |

## Development

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest -q
docker build -t kree:local .
```

```
kree/
  __main__.py        # CLI: run (default), login
  config.py          # env-only settings (pydantic-settings)
  app.py             # FastAPI app, lifespan runs Telethon in the same loop, /healthz
  openwa/client.py   # OpenWA send-text/send-media/download client (one attempt, no retries)
  openwa/webhook.py  # webhook route, auth, payload parsing (WhatsApp → Telegram)
  telegram/client.py # Telethon StringSession client, bot resolution, health
  telegram/handlers.py # bot message handler (Telegram → WhatsApp)
  telegram/media.py  # classify bot messages into WhatsApp media kinds
  relay/filters.py   # inbound filters
  relay/formatter.py # Telegram entities → WhatsApp markup, buttons, chunking
  relay/routing.py   # target group, quote map, duplicate check (in memory)
```

To release, run **Actions → Docker Build → Run workflow** on GitHub. Leave `version` blank to
auto-compute the next `YYYY.M.PATCH` (`scripts/next-version.sh`), or enter one. The workflow runs
the tests, builds `linux/amd64` and `linux/arm64`, and pushes `techblog/kree:<version>` and
`:latest` to Docker Hub. It creates the git tag only after the push succeeds, so a failed build
doesn't use up a version. It needs the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` repository
secrets.

## License

[Apache-2.0](LICENSE)
