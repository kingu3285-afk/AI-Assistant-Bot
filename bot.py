"""
Artify AI — Telegram Bot entry point.

Runs as an aiohttp web server so Replit can route Telegram webhook traffic
through the /api path. Health endpoints at /api/healthz and /api/health are
provided for the platform's startup check.
"""

import asyncio
import logging
import os
import secrets

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from config import BOT_TOKEN
from handlers import common, generate, admin, chat

# ── Server configuration ───────────────────────────────────────────────────────
PORT = int(os.environ.get("PORT", 6000))
BASE_PATH = "/api"
WEBHOOK_PATH = f"{BASE_PATH}/webhook"


def _get_webhook_secret() -> str:
    """
    Return a strong webhook secret.

    Priority:
    1. SESSION_SECRET env var (if set and at least 32 chars after stripping
       characters that Telegram doesn't allow)
    2. A cryptographically random 64-hex-char secret generated at startup
       (rotates on every deploy — acceptable because Telegram re-registers the
       webhook on startup anyway)
    """
    import re
    raw = os.environ.get("SESSION_SECRET", "")
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", raw)[:256]
    if len(cleaned) >= 32:
        return cleaned
    # Generate a secure random secret for this run
    generated = secrets.token_hex(32)
    logging.getLogger(__name__).warning(
        "SESSION_SECRET not set or too short — using a per-run random webhook secret. "
        "Set SESSION_SECRET (≥32 chars, A-Z a-z 0-9 _ -) in Secrets for a stable value."
    )
    return generated


WEBHOOK_SECRET = _get_webhook_secret()


def _get_webhook_url() -> str:
    domains = os.environ.get("REPLIT_DOMAINS", "")
    if not domains:
        return ""
    host = domains.split(",")[0].strip()
    return f"https://{host}{WEBHOOK_PATH}"


async def _on_startup(bot: Bot) -> None:
    logger = logging.getLogger(__name__)
    url = _get_webhook_url()
    if url:
        await bot.set_webhook(url, secret_token=WEBHOOK_SECRET)
        logger.info("✅ Webhook registered: %s", url)
    else:
        logger.warning("⚠️  REPLIT_DOMAINS not set — webhook not registered (dev mode)")


async def _on_shutdown(bot: Bot) -> None:
    await bot.delete_webhook()


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    logger = logging.getLogger(__name__)

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dp = Dispatcher(storage=MemoryStorage())

    # Router order matters — admin first so /admin and /broadcast are matched
    # before the catch-all chat router.
    dp.include_router(admin.router)
    dp.include_router(common.router)
    dp.include_router(generate.router)
    dp.include_router(chat.router)

    dp.startup.register(_on_startup)
    dp.shutdown.register(_on_shutdown)

    # ── aiohttp web app ────────────────────────────────────────────────────────
    app = web.Application()

    async def health(_req: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "artify-ai"})

    app.router.add_get(f"{BASE_PATH}/healthz", health)
    app.router.add_get(f"{BASE_PATH}/health", health)
    app.router.add_get("/", health)

    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=WEBHOOK_SECRET,
    ).register(app, path=WEBHOOK_PATH)

    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    logger.info("🚀 Artify AI running on port %d", PORT)
    logger.info("🔗 Webhook path: %s", WEBHOOK_PATH)

    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("⛔ Bot stopped.")
