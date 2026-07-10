# Telegram Freelance Auto-Poster

A long-running, production-ready Python application (built on **Telethon**) that
periodically posts a predefined freelance service offer into multiple Telegram
groups from your personal Telegram account. It behaves like a reliable
background service: automatic session reuse, reconnection, FloodWait handling
and per-chat failure isolation.

---

## Features

- **One-time authentication** — interactive login once, then the session is
  reused automatically from disk.
- **Automatic reconnection** — recovers from network drops and temporary
  Telegram errors.
- **FloodWait handling** — sleeps the required duration and retries.
- **Sequential scheduler** — posts to chats one at a time, in order, with random
  delays between posts (configurable) and between cycles (configurable).
- **Resilient** — a single failed chat never stops the service; failed chats are
  retried on the next cycle.
- **Detailed logging** — rotating file + console logs for every event.
- **Graceful shutdown** — `SIGINT`/`SIGTERM` stop the loop after the in-flight
  send completes.

---

## Installation

### 1. Prerequisites

- Python 3.11 or newer
- `pip` and `venv` (or your preferred environment manager)

### 2. Create and activate a virtual environment

```bash
cd project
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

---

## Obtaining API_ID and API_HASH

1. Open <https://my.telegram.org> in your browser.
2. Log in with your phone number.
3. Go to **API development tools**.
4. Create a new application (any name/short name).
5. Copy the **`api_id`** (a number) and **`api_hash`** (a hex string).

Keep these secret — they identify your Telegram application. The `API_HASH` is a
32-character hex string; do **not** add quotes or stray characters.

---

## Configuration

All configuration is supplied through environment variables in `.env`. Copy the
example file and edit it:

```bash
cp .env.example .env
```

### `.env` rules (important)

- **No quotes** around values (write `API_HASH=abc...`, not `API_HASH="abc..."`).
- **`TARGET_CHATS` must be on a SINGLE line**, chat identifiers separated by
  commas. `.env` parsers do **not** support multi-line values — if you split the
  list across several lines, only the first chat will be loaded and the bot will
  go straight to the cycle delay after that one chat.
- `MESSAGE_TEXT` is loaded from **`message.txt`** (see below). The `MESSAGE_TEXT`
  env var is only a fallback used when `message.txt` is absent.

`.env` contents:

```dotenv
API_ID=1234567
API_HASH=abcdef0123456789abcdef0123456789

SESSION_NAME=tg_freelance

# ALL on ONE line, comma separated
TARGET_CHATS=@group_one,@group_two,-1001234567890

# Delays
CHAT_DELAY_MIN=45
CHAT_DELAY_MAX=75
CYCLE_DELAY_MINUTES_MIN=60
CYCLE_DELAY_MINUTES_MAX=75

LOG_LEVEL=INFO
```

### Editing configuration

- **Adding chats** — add identifiers (username, `https://t.me/...` link, or
  numeric ID) to `TARGET_CHATS`, comma separated, **on one line**.
- **Changing the message** — edit `message.txt` (plain text, multi-line
  supported, formatting preserved). If `message.txt` is missing, the
  `MESSAGE_TEXT` env var is used.
- **Changing delays** — edit `CHAT_DELAY_MIN`/`CHAT_DELAY_MAX` (seconds) and
  `CYCLE_DELAY_MINUTES_MIN`/`CYCLE_DELAY_MINUTES_MAX` (minutes).
- **Changing log verbosity** — set `LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING`,
  `ERROR`, `CRITICAL`).

> Changes to `.env` or `message.txt` require a restart of the application.

---

## First authorization & session persistence

On the **first run**, Telethon prompts interactively for:

1. Your phone number
2. The login code sent to your Telegram app
3. Your two-factor (2FA) password, if enabled

After successful login, credentials are stored in `session/<SESSION_NAME>.session`
on disk. On every subsequent run the session is **reused automatically** — no
prompt appears. To re-authorize, delete the `session/*.session` file.

> **Headless / server deployment:** run the app once interactively to create the
> session file, then copy the `session/` directory to the server. Do **not** commit
> the session file to version control (it is your account credentials).

---

## Running the application

```bash
python main.py
```

Override the log level for a single run:

```bash
python main.py --log-level DEBUG
```

Stop gracefully with `Ctrl+C` (or send `SIGTERM`). The scheduler finishes the
current send and then exits cleanly.

For production, run under a supervisor (see **Deployment** below) so the process
restarts automatically after a crash or reboot.

---

## Logging

Logs are written to:

- `logs/tgposter.log` — rotating file (DEBUG and above, 10 MB × 5 backups)
- the console — at the configured `LOG_LEVEL`

Logged events include: startup, authorization, every sent message, skipped
chats, retries, reconnects, FloodWait, unexpected exceptions, and cycle
start/completion. If only one chat is configured, a warning is logged that the
between-chat delay will not apply.

---

## Troubleshooting

| Symptom | Cause / Fix |
|---|---|
| `API_ID / API_HASH are invalid` | Double-check values from my.telegram.org; ensure no quotes/stray chars. |
| `Stored session is invalid` | Delete `session/*.session` and re-authorize. |
| Bot sends to one chat then sleeps for minutes | `TARGET_CHATS` is on multiple lines or has only one valid chat — put all chats on **one comma-separated line**. |
| `Only 1 chat configured` warning | Same as above — the between-chat delay only applies with 2+ chats. |
| `No chats could be resolved` | Verify `TARGET_CHATS` identifiers; the chat may be private/deleted. |
| App exits immediately | Check `logs/tgposter.log` for the fatal error. |
| Message looks truncated | Ensure the full text is in `message.txt`, not split across `.env` lines. |

---

## Telegram RPC errors

- **`FloodWaitError`** — Telegram limits how often you may act. The app sleeps
  the required number of seconds and retries.
- **`SlowModeWaitError`** — the group enforces a per-user posting cooldown; the
  chat is skipped this cycle and retried next cycle.
- **`ChatWriteForbiddenError` / `UserBannedInChannelError`** — you cannot post in
  that chat (banned or read-only). The chat is skipped this cycle.
- **`ChatNotFoundError` / `ChannelPrivateError`** — the chat is currently
  unavailable; retried next cycle.

> Posting too frequently or to too many groups increases FloodWait risk. Keep
> `CHAT_DELAY_MIN` at a sensible value and respect group rules.

---

## FloodWait explanation

Telegram protects users from spam by issuing a **FloodWait** when you exceed an
internal rate limit. The error includes a `seconds` value: you must wait that
long before retrying the same action. This application catches the error, logs
it, sleeps the required duration (cancellable on shutdown), and retries that
single chat. Other chats are unaffected. If a second FloodWait occurs, the chat
is deferred to the next cycle.

---

## Deployment recommendations

- **systemd (Linux):** create a service unit with
  `Restart=always` and `RestartSec=10`; run after `network-online.target`.
- **Docker:** build an image with the venv, mount a volume for `session/`,
  `logs/` and `message.txt`, and set `restart: unless-stopped`.
- **supervisord:** use `autorestart=true`.
- Keep `API_HASH` and `*.session` out of version control and backups you share.
- Use a dedicated test group in `TARGET_CHATS` first to validate behavior.
- Monitor `logs/tgposter.log`; alert if the process is down or FloodWaits are
  frequent.

---

## Project structure

```
project/
├── main.py            # Entrypoint + lifecycle + signal handling
├── config.py          # Settings loading/validation
├── telegram_client.py # Telethon client manager + authentication
├── scheduler.py       # Sequential scheduler + sender + error handling
├── logger.py          # Logging setup (rotating file + console)
├── message.txt        # The posted message (multi-line supported)
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
├── .env               # your secrets (gitignored)
├── session/           # Persisted Telethon session (gitignored)
└── logs/              # Runtime logs (gitignored, auto-created)
```
