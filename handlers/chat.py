"""
Chat handler — handles free-form text messages in the default state.

Maintains per-user conversation history (up to MAX_HISTORY turns) in memory.
Supports /reset to wipe history.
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

MAX_HISTORY_TURNS = 8  # 8 exchanges = 16 messages stored
_user_history: dict[int, deque] = defaultdict(
    lambda: deque(maxlen=MAX_HISTORY_TURNS * 2)
)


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

    # Keep showing "typing…" while we wait for the API
    async def _keep_typing() -> None:
        while True:
            await message.bot.send_chat_action(
                chat_id=message.chat.id, action="typing"
            )
            await asyncio.sleep(4)

    typing_task = asyncio.create_task(_keep_typing())

    try:
        history = _user_history[uid]
        history.append({"role": "user", "content": user_text})
        reply = await generate_reply(list(history))
        history.append({"role": "assistant", "content": reply})
    finally:
        typing_task.cancel()

    await message.answer(f"🤖 {reply}")
