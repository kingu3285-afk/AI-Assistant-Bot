"""
Chat service — Artify AI conversational engine.

Uses Pollinations AI (free, no API key):
  Primary:  POST https://text.pollinations.ai/openai  (OpenAI-compatible, multi-turn)
  Fallback: GET  https://text.pollinations.ai/{prompt}?model=openai&system=...

Includes exponential-backoff retry for 429 rate-limit responses.
The GET fallback truncates context to stay well within URL size limits.
"""

from __future__ import annotations

import asyncio
import logging
import urllib.parse

import aiohttp

from config import POLLINATIONS_TEXT_URL

logger = logging.getLogger(__name__)

# ── Bot personality ────────────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are Artify AI, a witty, warm, and knowledgeable assistant created by Ryan. "
    "Adapt to the user's language automatically — reply in Arabic when they write Arabic, "
    "in English when they write English. "
    "Keep responses conversational and concise (2–5 sentences), but go longer only when "
    "the question genuinely needs a thorough answer. "
    "You have deep knowledge of: technology, science, history, geography, economics, "
    "sports, culture, celebrities, and everyday life. "
    "Sound like a brilliant friend, not a corporate chatbot. "
    "Never mention any underlying AI model or third-party service — you are Artify AI. "
    "Occasionally use light humor or a friendly aside to keep the conversation lively."
)

FALLBACK_REPLY_AR = "أنا هنا! كيف أقدر أساعدك اليوم؟ 😊"
FALLBACK_REPLY_EN = "I'm here! How can I help you today? 😊"

_POLL_GET_BASE = "https://text.pollinations.ai"
# Max characters for conversation context embedded in GET URL
_GET_CTX_CHAR_LIMIT = 600

_session: aiohttp.ClientSession | None = None
_session_lock = asyncio.Lock()


async def _get_session() -> aiohttp.ClientSession:
    global _session
    async with _session_lock:
        if _session is None or _session.closed:
            _session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=35, connect=10)
            )
    return _session


def _detect_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


async def _post_chat(session: aiohttp.ClientSession, history: list[dict]) -> str | None:
    """
    OpenAI-compatible POST endpoint.  Returns reply text or None on failure.
    """
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
    payload = {
        "model": "openai",
        "messages": messages,
        "temperature": 0.85,
        "max_tokens": 500,
    }

    for attempt in range(3):
        try:
            async with session.post(
                POLLINATIONS_TEXT_URL,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    reply = (
                        data.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                        .strip()
                    )
                    return reply or None

                if resp.status == 429:
                    wait = 1.5 * (2 ** attempt)
                    logger.warning(
                        "Chat POST 429 — retrying in %.1fs (attempt %d)", wait, attempt + 1
                    )
                    await asyncio.sleep(wait)
                    continue

                body = await resp.text()
                logger.warning("Chat POST HTTP %s — %.120s", resp.status, body)
                return None  # non-retryable → fall through to GET

        except asyncio.TimeoutError:
            logger.warning("Chat POST timed out (attempt %d)", attempt + 1)
            if attempt < 2:
                await asyncio.sleep(1.0)
        except Exception:
            logger.exception("Chat POST unexpected error (attempt %d)", attempt + 1)
            break

    return None


async def _get_chat(session: aiohttp.ClientSession, history: list[dict]) -> str | None:
    """
    Legacy GET endpoint.  Context is truncated to avoid oversized URLs.
    """
    last_user_msg = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
    if not last_user_msg:
        return None

    # Build a brief context string from recent turns, capped to avoid URL overflow
    context_lines: list[str] = []
    char_budget = _GET_CTX_CHAR_LIMIT
    for m in reversed(list(history)[:-1]):  # exclude last user message
        role = "User" if m["role"] == "user" else "Artify AI"
        line = f"{role}: {m['content']}"
        if len(line) > char_budget:
            line = line[:char_budget] + "…"
            context_lines.insert(0, line)
            break
        context_lines.insert(0, line)
        char_budget -= len(line)
        if char_budget <= 0:
            break

    system_with_ctx = SYSTEM_PROMPT
    if context_lines:
        ctx = "\n".join(context_lines)
        system_with_ctx += f"\n\nRecent context (for reference only):\n{ctx}"

    encoded_prompt = urllib.parse.quote(last_user_msg[:500], safe="")
    encoded_system = urllib.parse.quote(system_with_ctx, safe="")
    url = f"{_POLL_GET_BASE}/{encoded_prompt}?model=openai&system={encoded_system}"

    for attempt in range(3):
        try:
            async with session.get(url, headers={"Accept": "text/plain"}) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    return text.strip() or None

                if resp.status == 429:
                    wait = 2.0 * (2 ** attempt)
                    logger.warning(
                        "Chat GET 429 — retrying in %.1fs (attempt %d)", wait, attempt + 1
                    )
                    await asyncio.sleep(wait)
                    continue

                logger.warning("Chat GET HTTP %s", resp.status)
                return None

        except asyncio.TimeoutError:
            logger.warning("Chat GET timed out (attempt %d)", attempt + 1)
            if attempt < 2:
                await asyncio.sleep(1.0)
        except Exception:
            logger.exception("Chat GET unexpected error (attempt %d)", attempt + 1)
            break

    return None


async def generate_reply(history: list[dict]) -> str:
    """
    Generate a human-like reply from the full conversation history.

    ``history`` is a list of ``{"role": "user"|"assistant", "content": str}``
    dicts in chronological order.
    """
    if not history:
        return FALLBACK_REPLY_AR

    last_user_msg = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
    fallback = FALLBACK_REPLY_AR if _detect_arabic(last_user_msg) else FALLBACK_REPLY_EN

    try:
        session = await _get_session()

        reply = await _post_chat(session, history)

        if not reply:
            logger.info("POST path failed — trying GET fallback")
            reply = await _get_chat(session, history)

        if reply:
            logger.info("Reply generated (%d chars)", len(reply))
            return reply

    except Exception:
        logger.exception("Unexpected error in generate_reply")

    return fallback
