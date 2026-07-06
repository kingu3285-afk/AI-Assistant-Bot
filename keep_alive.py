"""
Keep-Alive — TEC STORE AI
═══════════════════════════════════════════════════════════════════
المشكلة التي يحلها هذا الملف:
  Replit Free تُوقف الـ container بعد فترة بدون طلبات خارجية.

الحل:
  ١. bot.py يشغّل aiohttp على PORT=8080 ويرد على /api/healthz بـ 200 OK.
     → هذا هو الـ "web server" الذي يُعطى رابطه لـ UptimeRobot.

  ٢. هذا الملف يشغّل thread منفصل يقوم بـ HTTP GET لـ /api/healthz
     كل 4 دقائق (داخلياً) لـ:
       أ) إبقاء aiohttp session دافئاً.
       ب) اكتشاف توقف الخادم مبكراً.
       ج) إعادة تشغيل العملية تلقائياً (SIGTERM) إذا فشل 3 مرات متتالية.

ملاحظة تقنية:
  Flask لا يُستخدم هنا لأن aiohttp يشغل نفس PORT=8080.
  تشغيل مكتبتين على نفس المنفذ مستحيل — aiohttp يكفي وحده.
═══════════════════════════════════════════════════════════════════
"""

import logging
import os
import signal
import threading
import time
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

# ── حماية من التشغيل المزدوج ──────────────────────────────────────────────────
_started   = False
_start_lock = threading.Lock()

# ── إعدادات ────────────────────────────────────────────────────────────────────
PING_INTERVAL_SEC   = 4 * 60   # كل 4 دقائق
PING_TIMEOUT_SEC    = 10       # مهلة كل طلب
MAX_FAILURES        = 3        # قبل إعادة تشغيل العملية
INITIAL_DELAY_SEC   = 20       # انتظر حتى يبدأ aiohttp


# ── دالة الـ ping ──────────────────────────────────────────────────────────────

def _ping_once(url: str) -> bool:
    """يرجع True إذا ردّ الخادم بـ 200 OK."""
    try:
        with urllib.request.urlopen(url, timeout=PING_TIMEOUT_SEC) as resp:
            return resp.status == 200
    except Exception:
        return False


# ── Thread الرئيسي ─────────────────────────────────────────────────────────────

def _keep_alive_thread(port: int) -> None:
    """
    يعمل كـ daemon thread مستقل عن bot.py تماماً.
    يُبقي aiohttp server نشطاً ويُعيد تشغيل العملية عند الفشل المتكرر.
    """
    url      = f"http://127.0.0.1:{port}/api/healthz"
    failures = 0

    logger.info("💓 Keep-Alive thread بدأ — سيضرب %s كل %d ث", url, PING_INTERVAL_SEC)
    time.sleep(INITIAL_DELAY_SEC)   # انتظر حتى يبدأ الـ server

    while True:
        ok = _ping_once(url)

        if ok:
            if failures > 0:
                logger.info("✅ Keep-Alive: الخادم عاد بعد %d فشل متتالي.", failures)
                failures = 0
            else:
                logger.debug("💓 Keep-Alive ping OK → %s", url)
        else:
            failures += 1
            logger.warning("⚠️ Keep-Alive ping فشل #%d/%d → %s", failures, MAX_FAILURES, url)

            if failures >= MAX_FAILURES:
                logger.error(
                    "🔴 Keep-Alive: %d فشل متتالي — إرسال SIGTERM لإعادة تشغيل البوت.",
                    failures,
                )
                os.kill(os.getpid(), signal.SIGTERM)
                return  # الـ thread ينتهي بعد الإشارة

        time.sleep(PING_INTERVAL_SEC)


# ── Public API ─────────────────────────────────────────────────────────────────

def keep_alive(port: int = 8080) -> None:
    """
    استدعِ هذه الدالة مرة واحدة من bot.py بعد بدء aiohttp.

    تُشغّل background thread يراقب /api/healthz كل 4 دقائق.
    محمية من التشغيل المزدوج — الاستدعاء الثاني يُتجاهل بأمان.

    رابط UptimeRobot:
      https://<your-replit-domain>/api/healthz
    """
    global _started

    with _start_lock:
        if _started:
            logger.warning("keep_alive() استُدعي مرتين — يُتجاهل.")
            return
        _started = True

    t = threading.Thread(
        target=_keep_alive_thread,
        args=(port,),
        daemon=True,
        name="keep-alive",
    )
    t.start()
    logger.info("✅ Keep-Alive thread انطلق على منفذ %d", port)
