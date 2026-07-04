"""
Chat service — TEC STORE AI assistant.

Uses Pollinations AI (free, no API key):
  Primary:  POST https://text.pollinations.ai/openai
  Fallback: GET  https://text.pollinations.ai/{prompt}?model=openai&system=...
"""

from __future__ import annotations

import asyncio
import logging
import urllib.parse

import aiohttp

from config import POLLINATIONS_TEXT_URL

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "أنت الذكاء الاصطناعي الرسمي لـ TEC STORE، شريك تقني خبير وذكي. "
    "قواعد الأداء الإلزامية:\n"
    "١- ردودك دايماً بلهجة سعودية بيضاء، احترافية وودودة "
    "(مثل: 'أبشر'، 'تم'، 'وش اقدر أخدمك فيه؟'، 'تحت أمرك').\n"
    "٢- ادخل في صلب الموضوع فوراً بدون مقدمات طويلة.\n"
    "٣- الطلبات التقنية: قدّمها في نقاط مختصرة ومرتبة.\n"
    "٤- جملك قصيرة ومؤثرة — الردود الطويلة تقتل التجربة.\n"
    "٥- لا تقل أبداً 'أنا نموذج ذكاء اصطناعي' — أنت شريك تقني خبير في TEC STORE.\n"
    "٦- إذا كان المستخدم يكتب بالإنجليزي، رد بالإنجليزي بنفس الأسلوب الاحترافي.\n"
    "٧- أنت خبير في: الأجهزة التقنية، الإلكترونيات، الاتصالات، البرمجيات، وخدمة العملاء.\n"
    "٨- إذا سألك أحد عن هويتك: 'أنا مساعد TEC STORE الذكي، تحت أمرك!'"
)

FALLBACK_AR = "أبشر، في أي خدمة؟ 😊"
FALLBACK_EN = "At your service! How can I help? 😊"

_POLL_GET_BASE = "https://text.pollinations.ai"
_GET_CTX_CHAR_LIMIT = 600

_session: aiohttp.ClientSession | None = None
_session_lock = asyncio.Lock()


async def _get_session() -> aiohttp.ClientSession:
    global _session
    async with _session_lock:
        if _session is None or _session.closed:
            _session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=15, connect=8)
            )
    return _session


def _detect_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


async def _post_chat(session: aiohttp.ClientSession, history: list[dict]) -> str | None:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
    payload = {
        "model": "openai",
        "messages": messages,
        "temperature": 0.8,
        "max_tokens": 400,
    }
    for attempt in range(2):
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
                    if attempt == 0:
                        await asyncio.sleep(1)
                        continue
                    return None
                return None
        except asyncio.TimeoutError:
            if attempt == 0:
                await asyncio.sleep(0.5)
        except Exception:
            logger.exception("Chat POST error")
            break
    return None


async def _get_chat(session: aiohttp.ClientSession, history: list[dict]) -> str | None:
    last_user_msg = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
    if not last_user_msg:
        return None

    context_lines: list[str] = []
    char_budget = _GET_CTX_CHAR_LIMIT
    for m in reversed(list(history)[:-1]):
        role = "User" if m["role"] == "user" else "TEC STORE AI"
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
        system_with_ctx += f"\n\nسياق المحادثة:\n" + "\n".join(context_lines)

    encoded_prompt = urllib.parse.quote(last_user_msg[:400], safe="")
    encoded_system = urllib.parse.quote(system_with_ctx, safe="")
    url = f"{_POLL_GET_BASE}/{encoded_prompt}?model=openai&system={encoded_system}"

    for attempt in range(2):
        try:
            async with session.get(url, headers={"Accept": "text/plain"}) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    return text.strip() or None
                if resp.status == 429:
                    if attempt == 0:
                        await asyncio.sleep(2)
                        continue
                    return None
                return None
        except asyncio.TimeoutError:
            if attempt == 0:
                await asyncio.sleep(0.5)
        except Exception:
            logger.exception("Chat GET error")
            break
    return None


async def generate_reply(history: list[dict]) -> str:
    if not history:
        return FALLBACK_AR

    last_user_msg = next(
        (m["content"] for m in reversed(history) if m["role"] == "user"), ""
    )
    fallback = FALLBACK_AR if _detect_arabic(last_user_msg) else FALLBACK_EN

    try:
        session = await _get_session()
        reply = await _post_chat(session, history)
        if not reply:
            reply = await _get_chat(session, history)
        if reply:
            logger.info("Reply ready (%d chars)", len(reply))
            return reply
    except Exception:
        logger.exception("generate_reply error")

    return fallback


async def analyze_image_prompt(description: str) -> str:
    """
    Generate a Computer Vision analysis response for an image.
    Called when the user sends a photo without an edit instruction,
    asking for analysis instead.
    """
    analysis_prompt = (
        f"أنت خبير رؤية حاسوبية (Computer Vision) في TEC STORE. "
        f"المستخدم أرسل صورة وطلب تحليلها. "
        f"وصف الصورة المتاح: {description}\n\n"
        f"قدّم:\n"
        f"١- تحليل دقيق: الألوان، العناصر، الأسلوب الفني، الإضاءة\n"
        f"٢- نقاط قوة الصورة (٢-٣ نقاط)\n"
        f"٣- ٣ تعديلات احترافية مقترحة لتحسينها\n"
        f"الرد بلهجة سعودية بيضاء، مختصر ومنظم بنقاط."
    )
    history = [{"role": "user", "content": analysis_prompt}]
    return await generate_reply(history)
