"""
Chat handler — handles free-form text messages in the default state.

Fixes for freezing / hanging:
  - Per-user asyncio.Lock  → only one request per user at a time; second message
    while first is processing gets a "wait" notice instead of queuing up.
  - Hard 20-second timeout  → if Pollinations is slow/rate-limited, user gets a
    friendly retry message instead of an infinite wait.
  - History trimmed to 6 turns (12 messages) → smaller payloads, faster responses.
"""

import asyncio
import logging
from collections import defaultdict, deque

from aiogram import Router, Bot, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.state import default_state
from aiogram.types import Message

from services.chat_api import generate_reply
from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="chat_handler")

MAX_HISTORY_TURNS = 6                     # 6 exchanges = 12 messages
REPLY_TIMEOUT_SECONDS = 20               # hard cap per request

_user_history: dict[int, deque] = defaultdict(
    lambda: deque(maxlen=MAX_HISTORY_TURNS * 2)
)
# One lock per user — prevents concurrent requests from the same user
_user_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


@router.message(Command("reset"))
async def cmd_reset(message: Message) -> None:
    uid = message.from_user.id
    _user_history[uid].clear()
    await message.answer(
        "🔄 تم مسح سجل المحادثة! نبدأ من جديد 😊\n"
        "أرسل أي رسالة وسأكون هنا."
    )


@router.message(StateFilter(default_state), F.text)
async def handle_chat(message: Message, bot: Bot) -> None:
    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    uid = message.from_user.id
    user_text = message.text.strip()
    lock = _user_locks[uid]

    # If already processing a request for this user, tell them to wait
    if lock.locked():
        await message.answer("⏳ لحظة، لا تزال رسالتك السابقة قيد المعالجة…")
        return

    async def _keep_typing() -> None:
        while True:
            try:
                await message.bot.send_chat_action(
                    chat_id=message.chat.id, action="typing"
                )
            except Exception:
                pass
            await asyncio.sleep(4)

    async with lock:
        typing_task = asyncio.create_task(_keep_typing())
        reply: str | None = None

        try:
            history = _user_history[uid]
            history.append({"role": "user", "content": user_text})

            reply = await asyncio.wait_for(
                generate_reply(list(history)),
                timeout=REPLY_TIMEOUT_SECONDS,
            )
            history.append({"role": "assistant", "content": reply})

        except asyncio.TimeoutError:
            # Remove the user message we optimistically appended
            if history and history[-1]["role"] == "user":
                history.pop()
            logger.warning("Reply timeout for user %d", uid)
            reply = None

        except Exception:
            if history and history[-1]["role"] == "user":
                history.pop()
            logger.exception("Unexpected error for user %d", uid)
            reply = None

        finally:
            typing_task.cancel()

    if reply:
        await message.answer(f"🤖 {reply}")
    else:
        await message.answer(
            "⚠️ الخادم مشغول الآن، حاول مرة ثانية بعد لحظة 🙏"
        )
