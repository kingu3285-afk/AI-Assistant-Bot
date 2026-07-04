"""
Keep-Alive Server — TEC STORE AI
يشغّل Flask server في thread منفصل على /health
عشان UptimeRobot يقدر يضرب البوت ويمنعه من النوم.
"""

import logging
import threading

from flask import Flask, jsonify

logger = logging.getLogger(__name__)

app = Flask(__name__)


@app.route("/")
@app.route("/health")
@app.route("/api/healthz")
def health():
    return jsonify({"status": "ok", "service": "tec-store-ai"})


def keep_alive(port: int = 8080) -> None:
    """
    شغّل Flask في background thread.
    استدعاء واحد فقط من bot.py قبل بدء البوت.
    """
    def _run():
        # werkzeug debug=False + use_reloader=False ضروري داخل thread
        app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    logger.info("✅ Keep-Alive server شغّال على منفذ %d", port)
