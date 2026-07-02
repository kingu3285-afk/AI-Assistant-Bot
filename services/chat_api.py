"""
Chat service — Artify AI conversational engine.

Uses the Pollinations OpenAI-compatible endpoint (POST /openai) so we can pass
the full multi-turn conversation history and get genuinely varied, human-like
replies without needing an API key.
"""

from __future__ import annotations

import logging
import asyncio
import aiohttp

from config import POLLINATIONS_TEXT_URL

logger = logging.getLogger(__name__)

# ── Bot identity & behaviour ───────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are Artify AI, a witty, warm, and knowledgeable assistant created by Ryan. "
    "You adapt to the user's language automatically — reply in Arabic when they write "
    "Arabic, and in English when they write English. "
    "Keep responses conversational and concise (2–5 sentences), but go longer only "
    "when the question genuinely needs a thorough answer. "
    "You have deep knowledge of: technology, science, history, geography, economics, "
    "sports, culture, celebrities, and everyday life. "
    "You sound like a brilliant friend, not a corporate chatbot. "
    "Never mention any underlying AI model or third-party service — you are Artify AI. "
    "Occasionally use light humor or a friendly aside to keep the conversation lively."
)

FALLBACK_REPLY_AR = "أنا هنا! كيف أقدر أساعدك اليوم؟ 😊"
FALLBACK_REPLY_EN = "I'm here! How can I help you today? 😊"

# Keep conversations alive with a persistent session
_session: aiohttp.ClientSession | None = None
_session_lock = asyncio.Lock()


async def _get_session() -> aiohttp.ClientSession:
    global _session
    async with _session_lock:
        if _session is None or _session.closed:
            timeout = aiohttp.ClientTimeout(total=30, connect=10)
            _session = aiohttp.ClientSession(timeout=timeout)
    return _session


def _detect_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


async def generate_reply(history: list[dict]) -> str:
    """
    Generate a human-like reply using the full conversation history.

    ``history`` is a list of dicts with ``role`` ('user' | 'assistant') and
    ``content`` keys, in chronological order.
    """
    if not history:
        return FALLBACK_REPLY_AR

    # Detect language from the last user message for fallback selection
    last_user_msg = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
    fallback = FALLBACK_REPLY_AR if _detect_arabic(last_user_msg) else FALLBACK_REPLY_EN

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    payload = {
        "model": "openai-large",   # best free model on Pollinations
        "messages": messages,
        "temperature": 0.85,        # human-level variance
        "max_tokens": 600,
    }

    try:
        session = await _get_session()
        async with session.post(
            POLLINATIONS_TEXT_URL,
            json=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        ) as response:
            if response.status != 200:
                body = await response.text()
                logger.warning(
                    "Chat API HTTP %s — body: %.200s", response.status, body
                )
                return fallback

            data = await response.json(content_type=None)
            reply = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )

            if not reply:
                logger.warning("Chat API returned empty content")
                return fallback

            logger.info("Chat reply generated (%d chars)", len(reply))
            return reply

    except asyncio.TimeoutError:
        logger.warning("Chat API timed out")
        return fallback
    except Exception:
        logger.exception("Unexpected error calling chat API")
        return fallback
