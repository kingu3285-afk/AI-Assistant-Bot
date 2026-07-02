# Artify AI — Telegram Bot

A premium, human-like AI assistant Telegram bot with image generation and editing. Built with aiogram 3.x and Pollinations AI (100% free, no API keys needed).

## Run & Operate

- **Start bot:** handled automatically by the `artifacts/api-server: API Server` workflow
- **Python venv:** `.venv/` at workspace root (created once, persists across restarts)
- **Install/update deps:** `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- **Webhook path:** `/api/webhook` (registered automatically on startup via `REPLIT_DOMAINS`)
- **Health check:** `/api/healthz`

## Stack

- Python 3.13, aiogram 3.15 (async Telegram framework)
- aiohttp (HTTP client + webhook server)
- Pollinations AI — free text + image APIs, no key required
  - Chat: `https://text.pollinations.ai/openai` (POST, OpenAI-compatible) with GET fallback
  - Images: `https://image.pollinations.ai/prompt/{prompt}` + optional `?image=` for editing
- Temp image proxy: `0x0.st` (used to get a token-free public URL for image editing)

## Project Structure

```
bot.py                  # Entry point: aiohttp server + aiogram dispatcher
config.py               # Env var loading (BOT_TOKEN, ADMIN_ID, API URLs)
requirements.txt        # Python dependencies
handlers/
  common.py             # /start, /help, subscription callback
  chat.py               # Free-text chat + /reset
  generate.py           # /generate, /imagine, photo editing flow
  admin.py              # /admin stats, /broadcast
services/
  chat_api.py           # Pollinations text API (POST→GET fallback, retry logic)
  image_api.py          # Pollinations image API (generation + editing), temp proxy
utils/
  states.py             # FSM states (GenerateImageStates, EditImageStates)
  stats.py              # In-memory counters (reset on restart)
  subscription.py       # Channel membership check + keyboard
```

## Required Secrets

| Secret | Description |
|--------|-------------|
| `BOT_TOKEN` | Telegram bot token from @BotFather |
| `SESSION_SECRET` | ≥32-char webhook secret (A-Z a-z 0-9 _ -). If absent, a per-run random secret is generated automatically. |

Optional:
| `ADMIN_ID` | Telegram user ID for admin commands (default: `7233186756`) |

## Key Features

1. **Human-like chat** — full multi-turn conversation history (8 turns), auto language detection (Arabic/English), warm personality
2. **Image generation** — `/generate` or `/imagine`, Arabic prompt translation, smart intent detection (versus/before-after splits)
3. **Image editing** — send any photo (with caption or wait for prompt), bot edits via Pollinations image-to-image. Bot token is never sent externally.
4. **Admin panel** — `/admin` for stats, `/broadcast` for mass messaging
5. **Subscription gate** — users must join configured Telegram channels before using the bot

## Architecture Decisions

- **POST→GET fallback in chat:** POST endpoint is preferred (full history, better responses). GET fallback handles cases where POST is rate-limited or unavailable; context is truncated to 600 chars to stay within URL limits.
- **Secure image editing proxy:** Telegram file URLs contain the bot token. We download the photo server-side and re-upload to `0x0.st` to get a clean, credential-free public URL before passing it to Pollinations.
- **Per-run webhook secret:** If `SESSION_SECRET` is absent/weak, a cryptographically random secret is generated at startup. Telegram re-registers the webhook on every boot so this is safe.
- **Shared aiohttp sessions:** One session per service module (chat/image), created lazily and reused for connection pooling.
- **In-memory storage:** FSM state (MemoryStorage) and stats reset on restart. Upgrade to Redis/DB for persistence.

## User Preferences

_Populate as you build._

## Gotchas

- Run `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt` if `.venv` is missing (e.g. after a clean clone).
- The workflow uses the absolute path `/home/runner/workspace/.venv/bin/python` — do not move the venv.
- Pollinations' free tier is rate-limited; the chat service retries with exponential backoff (up to 3 attempts each for POST and GET paths).
- `stats.py` counters are in-memory only — they reset on every bot restart.
