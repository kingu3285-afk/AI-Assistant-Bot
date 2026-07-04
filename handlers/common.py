"""
Common handlers — /start, /help, subscription callback.
Branded for TEC STORE.
"""

import logging

from aiogram import Router, Bot
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery

from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="common_handler")


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot) -> None:
    user = message.from_user
    if not await check_subscription(bot, user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await message.answer(
        f"🟢 <b>أهلاً {user.full_name}!</b>\n"
        "مساعد <b>TEC STORE</b> الذكي — تحت أمرك.\n\n"
        "وش اقدر أخدمك فيه؟ 👇\n"
        "• 💬 محادثة ذكية — اكتب مباشرة\n"
        "• 🎨 توليد صور — /generate\n"
        "• 🔍 تحليل صور — أرسل أي صورة\n"
        "• ✏️ تعديل صور — صورة + وصف التعديل\n\n"
        "/help لقائمة الأوامر"
    )


@router.message(Command("help"))
async def cmd_help(message: Message, bot: Bot) -> None:
    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await message.answer(
        "📋 <b>أوامر TEC STORE AI</b>\n\n"
        "💬 <b>محادثة:</b> اكتب مباشرة\n"
        "🎨 <b>توليد صورة:</b> /generate أو /imagine\n"
        "🔍 <b>تحليل صورة:</b> أرسل الصورة بدون تعليق\n"
        "✏️ <b>تعديل صورة:</b> أرسل الصورة + وصف التعديل\n"
        "🔄 <b>مسح المحادثة:</b> /reset\n\n"
        "<i>تحت أمرك دايماً ✅</i>"
    )


@router.callback_query(lambda c: c.data == "check_subscription")
async def callback_check_subscription(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer("جاري التحقق…")

    if not await check_subscription(bot, callback.from_user.id):
        await callback.message.edit_text(
            SUBSCRIPTION_MESSAGE
            + "\n\n⚠️ <b>لم يتم التحقق بعد. تأكد من الاشتراك في جميع القنوات.</b>",
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await callback.message.delete()
    await callback.message.answer(
        f"✅ <b>تم التحقق!</b>\n\n"
        f"أهلاً <b>{callback.from_user.full_name}</b> — وش اقدر أخدمك فيه؟"
    )
