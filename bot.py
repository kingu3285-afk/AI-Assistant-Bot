"""
TEC STORE AI — Telegram Bot entry point.

يعمل على ثلاث بيئات تلقائياً:
  Render  — يقرأ RENDER_EXTERNAL_URL لتسجيل Webhook
  Replit  — يقرأ REPLIT_DOMAINS
  Local   — بدون Webhook (للتجربة المحلية فقط)

ميزات التشغيل الدائم:
  - aiohttp server يرد على /health و /api/healthz لـ UptimeRobot
  - مراقب اتصال Telegram كل 30 ثانية مع إعادة اتصال تلقائية
  - إشعارات Admin فورية عند التشغيل/التوقف/الانقطاع
  - تسجيل الأخطاء في error.log (حد 5MB)
"""

import asyncio
import logging
import os
import secrets
import sys
import time
from logging.handlers import RotatingFileHandler

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from config import BOT_TOKEN, ADMIN_ID
from aiogram.types import BotCommand, BotCommandScopeDefault
from handlers import common, generate, admin, chat, sales
from keep_alive import keep_alive


# ── إعداد السجلات ──────────────────────────────────────────────────────────────

def _setup_logging() -> None:
    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    file_handler = RotatingFileHandler(
        "error.log", maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8"
    )
    file_handler.setLevel(logging.WARNING)
    file_handler.setFormatter(logging.Formatter(fmt))
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[logging.StreamHandler(sys.stdout), file_handler],
    )


# ── اكتشاف البيئة ──────────────────────────────────────────────────────────────

PORT = int(os.environ.get("PORT", 8080))
WEBHOOK_PATH = "/api/webhook"


def _get_platform() -> str:
    if os.environ.get("RENDER_EXTERNAL_URL"):
        return "render"
    if os.environ.get("REPLIT_DOMAINS"):
        return "replit"
    return "local"


def _get_webhook_url() -> str:
    platform = _get_platform()
    if platform == "render":
        base = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        return f"{base}{WEBHOOK_PATH}"
    if platform == "replit":
        host = os.environ.get("REPLIT_DOMAINS", "").split(",")[0].strip()
        return f"https://{host}{WEBHOOK_PATH}"
    return ""


def _get_webhook_secret() -> str:
    import re
    raw = os.environ.get("SESSION_SECRET", "")
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", raw)[:256]
    return cleaned if len(cleaned) >= 32 else secrets.token_hex(32)


PLATFORM = _get_platform()
WEBHOOK_SECRET = _get_webhook_secret()


# ── إشعارات Admin ──────────────────────────────────────────────────────────────

async def _notify_admin(bot: Bot, text: str) -> None:
    if not ADMIN_ID:
        return
    try:
        await bot.send_message(ADMIN_ID, text, parse_mode=ParseMode.HTML)
    except Exception:
        logging.getLogger(__name__).warning("تعذّر إرسال إشعار Admin.")


# ── Startup / Shutdown ─────────────────────────────────────────────────────────

async def _on_startup(bot: Bot) -> None:
    logger = logging.getLogger(__name__)
    url = _get_webhook_url()
    if url:
        await bot.set_webhook(url, secret_token=WEBHOOK_SECRET)
        logger.info("✅ Webhook: %s", url)
    else:
        logger.warning("⚠️ لا يوجد Webhook URL — تأكد من ضبط متغيرات البيئة.")

    # ── قائمة الأوامر تظهر في تليجرام ─────────────────────────────────────────
    await bot.set_my_commands(
        [
            BotCommand(command="start",    description="🏠 ابدأ من هنا"),
            BotCommand(command="menu",     description="🛒 خدمات TEC STORE والأسعار"),
            BotCommand(command="help",     description="🆘 التواصل مع الدعم الفني"),
            BotCommand(command="generate", description="🎨 توليد صورة بالذكاء الاصطناعي"),
            BotCommand(command="reset",    description="🔄 مسح سجل المحادثة"),
        ],
        scope=BotCommandScopeDefault(),
    )
    logger.info("✅ تم تسجيل قائمة الأوامر في تليجرام.")

    await _notify_admin(
        bot,
        f"🟢 <b>TEC STORE AI — تم التشغيل</b>\n"
        f"🖥 البيئة: <b>{PLATFORM.upper()}</b>\n"
        f"🔗 Webhook: <code>{url or 'غير مضبوط'}</code>"
    )


async def _on_shutdown(bot: Bot) -> None:
    logging.getLogger(__name__).warning("🔴 البوت يتوقف…")
    await _notify_admin(bot, "🔴 <b>TEC STORE AI — توقف البوت.</b> سيعيد التشغيل تلقائياً.")
    await bot.delete_webhook()


# ── مراقب الاتصال بـ Telegram ─────────────────────────────────────────────────

async def _connection_watchdog(bot: Bot) -> None:
    """يتحقق من اتصال Telegram كل 30 ثانية ويُعيد المحاولة عند الفشل."""
    logger = logging.getLogger(__name__ + ".watchdog")
    failures = 0
    while True:
        await asyncio.sleep(30)
        try:
            await bot.get_me()
            if failures > 0:
                logger.info("✅ الاتصال استُعيد بعد %d محاولة.", failures)
                await _notify_admin(bot, f"🟢 <b>الاتصال استُعيد</b> بعد {failures} محاولة.")
                failures = 0
        except Exception as e:
            failures += 1
            logger.warning("⚠️ فشل الاتصال #%d: %s", failures, e)
            if failures == 1:
                await _notify_admin(bot, "⚠️ <b>انقطاع الاتصال</b> — يعيد المحاولة كل 5 ثوانٍ…")
            await asyncio.sleep(5)


# ── Heartbeat داخلي — يُنشّط الخادم ذاتياً كل 5 دقائق ────────────────────────

async def _self_ping(port: int) -> None:
    """
    Ping ذاتي لـ /api/healthz كل 5 دقائق عبر asyncio + aiohttp.

    الهدف:
      ١- إبقاء event loop نشطاً ومنع أي idle-timeout داخلي.
      ٢- إبقاء اتصال aiohttp session دافئاً (warm connection).
      ٣- كشف أي توقف مبكر في الـ HTTP server قبل أن تكتشفه جهة خارجية.

    ملاحظة: على Replit Free يبقى الـ VM نشطاً طالما فيه اتصال Telegram مفتوح
    (يعمل Webhook)؛ هذه الدالة تُضيف طبقة حماية إضافية.
    """
    logger  = logging.getLogger(__name__ + ".selfping")
    url     = f"http://127.0.0.1:{port}/api/healthz"
    interval = 5 * 60          # 5 دقائق
    timeout  = aiohttp.ClientTimeout(total=10)
    consecutive_failures = 0

    await asyncio.sleep(15)    # انتظر حتى يبدأ الـ server

    while True:
        try:
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(url) as resp:
                    if resp.status == 200:
                        if consecutive_failures:
                            logger.info("✅ Self-ping: الخادم عاد. فشل سابق: %d", consecutive_failures)
                            consecutive_failures = 0
                        else:
                            logger.debug("💓 Self-ping OK — %s", url)
                    else:
                        raise ValueError(f"كود غير متوقع: {resp.status}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            consecutive_failures += 1
            logger.warning("⚠️ Self-ping فشل #%d: %s", consecutive_failures, exc)

        await asyncio.sleep(interval)


# ── التطبيق الرئيسي ────────────────────────────────────────────────────────────

async def main() -> None:
    _setup_logging()
    logger = logging.getLogger(__name__)
    logger.info("🚀 TEC STORE AI | بيئة: %s | منفذ: %d", PLATFORM.upper(), PORT)

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin.router)
    dp.include_router(sales.router)   # قبل generate عشان SalesStates.waiting_for_receipt تأخذ الأولوية
    dp.include_router(common.router)
    dp.include_router(generate.router)
    dp.include_router(chat.router)
    dp.startup.register(_on_startup)
    dp.shutdown.register(_on_shutdown)

    # ── aiohttp Web Server ─────────────────────────────────────────────────────
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "tec-store-ai", "platform": PLATFORM})

    # مسارات متعددة — UptimeRobot يقدر يضرب أي منها
    for path in ("/", "/health", "/api/health", "/api/healthz"):
        app.router.add_get(path, health)

    SimpleRequestHandler(dp, bot, secret_token=WEBHOOK_SECRET).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    logger.info("🌐 Web server شغّال على port %d", PORT)

    # ── Keep-Alive thread (daemon) — يراقب /api/healthz كل 4 دقائق ──────────
    keep_alive(PORT)

    watchdog  = asyncio.create_task(_connection_watchdog(bot))
    selfping  = asyncio.create_task(_self_ping(PORT))

    try:
        await asyncio.Event().wait()
    finally:
        for task in (watchdog, selfping):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await runner.cleanup()
        await bot.session.close()
        logging.getLogger(__name__).info("🧹 تم تنظيف الموارد.")


if __name__ == "__main__":
    _restart_delay = 5   # ثوانٍ أولية بين كل إعادة تشغيل
    _max_delay     = 60  # حد أقصى للانتظار

    while True:
        try:
            asyncio.run(main())
            # إذا انتهى main() بشكل طبيعي (نادر) — أعد التشغيل
            print("⚠️ main() انتهى — إعادة التشغيل...")
        except KeyboardInterrupt:
            print("⛔ تم إيقاف البوت.")
            break
        except Exception as _err:
            print(f"💥 خطأ غير متوقع: {_err} — إعادة التشغيل بعد {_restart_delay}s")
            time.sleep(_restart_delay)
            _restart_delay = min(_restart_delay * 2, _max_delay)
            continue
        # إعادة تشغيل ناجحة — reset الـ delay
        _restart_delay = 5
