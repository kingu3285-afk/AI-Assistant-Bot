"""
TEC STORE AI — Telegram Bot entry point.

ميزات التشغيل الدائم:
  - مراقبة اتصال Telegram API باستمرار
  - إعادة اتصال تلقائية عند الانقطاع (كل 5 ثوانٍ)
  - تسجيل الأخطاء في error.log
  - إشعار فوري للـ Admin عند توقف الخدمة أو إعادة تشغيلها
"""

import asyncio
import logging
import os
import secrets
import sys
from logging.handlers import RotatingFileHandler

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from config import BOT_TOKEN, ADMIN_ID
from handlers import common, generate, admin, chat

# ── إعداد السجلات ─────────────────────────────────────────────────────────────

def _setup_logging() -> None:
    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    # ملف error.log يحتفظ بآخر 5MB من الأخطاء فقط
    error_handler = RotatingFileHandler(
        "error.log", maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8"
    )
    error_handler.setLevel(logging.WARNING)
    error_handler.setFormatter(logging.Formatter(fmt))
    handlers.append(error_handler)

    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


# ── إعدادات السيرفر ────────────────────────────────────────────────────────────

PORT = int(os.environ.get("PORT", 6000))
BASE_PATH = "/api"
WEBHOOK_PATH = f"{BASE_PATH}/webhook"


def _get_webhook_secret() -> str:
    import re
    raw = os.environ.get("SESSION_SECRET", "")
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", raw)[:256]
    if len(cleaned) >= 32:
        return cleaned
    generated = secrets.token_hex(32)
    logging.getLogger(__name__).warning(
        "SESSION_SECRET غير مضبوط — سيُستخدم webhook secret عشوائي لهذه الجلسة."
    )
    return generated


WEBHOOK_SECRET = _get_webhook_secret()


def _get_webhook_url() -> str:
    domains = os.environ.get("REPLIT_DOMAINS", "")
    if not domains:
        return ""
    host = domains.split(",")[0].strip()
    return f"https://{host}{WEBHOOK_PATH}"


# ── إشعارات Admin ──────────────────────────────────────────────────────────────

async def _notify_admin(bot: Bot, text: str) -> None:
    if not ADMIN_ID:
        return
    try:
        await bot.send_message(ADMIN_ID, text, parse_mode=ParseMode.HTML)
    except Exception:
        logging.getLogger(__name__).warning("ما قدرت أرسل إشعار للـ Admin.")


# ── Startup / Shutdown ─────────────────────────────────────────────────────────

async def _on_startup(bot: Bot) -> None:
    logger = logging.getLogger(__name__)
    url = _get_webhook_url()
    if url:
        await bot.set_webhook(url, secret_token=WEBHOOK_SECRET)
        logger.info("✅ Webhook: %s", url)
    else:
        logger.warning("⚠️ REPLIT_DOMAINS غير مضبوط — Webhook لم يُسجَّل.")

    await _notify_admin(
        bot,
        "🟢 <b>TEC STORE AI — تم التشغيل</b>\n"
        f"🔗 Webhook: <code>{url or 'غير متاح'}</code>\n"
        "✅ البوت جاهز لاستقبال الرسائل."
    )


async def _on_shutdown(bot: Bot) -> None:
    logger = logging.getLogger(__name__)
    logger.warning("🔴 البوت يتوقف — يتم إلغاء Webhook…")

    await _notify_admin(
        bot,
        "🔴 <b>TEC STORE AI — توقف البوت</b>\n"
        "⚠️ تم اكتشاف إيقاف تشغيل.\n"
        "سيعيد التشغيل تلقائياً عند استئناف الخدمة."
    )
    await bot.delete_webhook()


# ── حلقة مراقبة الاتصال ──────────────────────────────────────────────────────

async def _connection_watchdog(bot: Bot) -> None:
    """
    يراقب الاتصال بـ Telegram API كل 30 ثانية.
    في حال فشل الاتصال، يعيد المحاولة كل 5 ثوانٍ مع تسجيل الخطأ.
    """
    logger = logging.getLogger(__name__ + ".watchdog")
    consecutive_failures = 0

    while True:
        await asyncio.sleep(30)
        try:
            await bot.get_me()
            if consecutive_failures > 0:
                logger.info("✅ الاتصال بـ Telegram عاد بعد %d فشل.", consecutive_failures)
                await _notify_admin(
                    bot,
                    f"🟢 <b>TEC STORE AI — الاتصال استُعيد</b>\n"
                    f"بعد {consecutive_failures} محاولة."
                )
                consecutive_failures = 0
        except Exception as e:
            consecutive_failures += 1
            logger.warning(
                "⚠️ فشل التواصل مع Telegram (محاولة %d): %s", consecutive_failures, e
            )

            if consecutive_failures == 1:
                await _notify_admin(
                    bot,
                    "⚠️ <b>TEC STORE AI — انقطاع الاتصال</b>\n"
                    "يحاول إعادة الاتصال كل 5 ثوانٍ…"
                )

            # إعادة المحاولة كل 5 ثوانٍ عند الانقطاع
            await asyncio.sleep(5)


# ── التطبيق الرئيسي ────────────────────────────────────────────────────────────

async def main() -> None:
    _setup_logging()
    logger = logging.getLogger(__name__)

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin.router)
    dp.include_router(common.router)
    dp.include_router(generate.router)
    dp.include_router(chat.router)

    dp.startup.register(_on_startup)
    dp.shutdown.register(_on_shutdown)

    # ── aiohttp web app ────────────────────────────────────────────────────────
    app = web.Application()

    async def health(_req: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "tec-store-ai"})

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

    logger.info("🚀 TEC STORE AI — منفذ %d", PORT)

    # تشغيل مراقب الاتصال في الخلفية
    watchdog = asyncio.create_task(_connection_watchdog(bot))

    try:
        await asyncio.Event().wait()
    finally:
        watchdog.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("⛔ تم إيقاف البوت.")
