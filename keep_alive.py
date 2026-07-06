"""
Keep-Alive Server — TEC STORE AI
يشغّل Flask server في thread منفصل على /api/healthz
عشان UptimeRobot يقدر يضرب البوت ويمنعه من النوم.

ميزات:
  - /api/healthz يرجع 200 OK دائماً
  - حماية من التشغيل المزدوج (idempotent)
  - Flask thread مع إعادة تشغيل تلقائية عند الانهيار
  - Self-ping watchdog يراقب الـ server كل 4 دقائق ويعيد Flask إذا توقف
"""

import logging
import os
import signal
import threading
import time
import urllib.error
import urllib.request

from flask import Flask, jsonify

logger = logging.getLogger(__name__)

app = Flask(__name__)

# ── حماية من التشغيل المزدوج ──────────────────────────────────────────────────
_started = False
_start_lock = threading.Lock()


# ── Endpoints ──────────────────────────────────────────────────────────────────

@app.route("/")
@app.route("/health")
@app.route("/api/health")
@app.route("/api/healthz")
def health():
    """UptimeRobot يضرب هنا — يرجع 200 OK دائماً."""
    return jsonify({"status": "ok", "service": "tec-store-ai"}), 200


# ── Flask runner with auto-restart ─────────────────────────────────────────────

_flask_port: int = 8080


def _run_flask() -> None:
    """شغّل Flask مع إعادة تشغيل تلقائية عند أي خطأ."""
    while True:
        try:
            logger.info("🌐 Keep-Alive Flask يبدأ على منفذ %d", _flask_port)
            app.run(host="0.0.0.0", port=_flask_port, debug=False, use_reloader=False)
        except OSError as e:
            # المنفذ مشغول من aiohttp — لا داعي لـ Flask في هذه البيئة
            logger.warning("⚠️ Keep-Alive: المنفذ %d مشغول (%s) — Flask لن يعمل.", _flask_port, e)
            return
        except Exception as e:
            logger.error("❌ Keep-Alive Flask انهار: %s — إعادة التشغيل بعد 5 ثوانٍ", e)
            time.sleep(5)


# ── Self-ping watchdog ─────────────────────────────────────────────────────────

def _self_ping_watchdog() -> None:
    """
    يضرب /api/healthz كل 4 دقائق للتأكد أن الـ server يرد.
    إذا فشل 3 مرات متتالية يُرسل SIGTERM لإعادة تشغيل العملية الكاملة
    (ينطبق على Render/Replit اللي يعيد تشغيل الـ process تلقائياً).
    """
    url = f"http://127.0.0.1:{_flask_port}/api/healthz"
    failures = 0
    time.sleep(20)  # انتظر حتى يبدأ الـ server

    while True:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                if resp.status == 200:
                    if failures > 0:
                        logger.info("✅ Self-ping: الخادم عاد للعمل بعد %d فشل.", failures)
                        failures = 0
                else:
                    raise ValueError(f"كود غير متوقع: {resp.status}")
        except Exception as e:
            failures += 1
            logger.warning("⚠️ Self-ping فشل #%d: %s", failures, e)
            if failures >= 3:
                logger.error(
                    "🔴 Self-ping: %d فشل متتالي — إرسال SIGTERM لإعادة تشغيل العملية.",
                    failures,
                )
                # أرسل SIGTERM للعملية الحالية — المشغّل (Render/Replit) يعيد التشغيل
                os.kill(os.getpid(), signal.SIGTERM)
                return

        time.sleep(240)  # كل 4 دقائق


# ── Public API ─────────────────────────────────────────────────────────────────

def keep_alive(port: int = 8080) -> None:
    """
    شغّل Flask + self-ping watchdog في background threads.
    استدعاء واحد فقط من bot.py — محمي من التشغيل المزدوج.
    """
    global _started, _flask_port

    with _start_lock:
        if _started:
            logger.warning("keep_alive() استُدعي مرتين — يتجاهل الاستدعاء الثاني.")
            return
        _started = True
        _flask_port = port

    # Flask thread مع إعادة تشغيل تلقائية
    threading.Thread(target=_run_flask, daemon=True, name="keep-alive-flask").start()

    # Watchdog thread
    threading.Thread(target=_self_ping_watchdog, daemon=True, name="keep-alive-watchdog").start()

    logger.info("✅ Keep-Alive جاهز — /api/healthz على منفذ %d", port)
