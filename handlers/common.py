"""
Common handlers — /start, /help, subscription callback.
Branded for TEC STORE — لهجة سعودية ودودة واحترافية.
"""

import logging

from aiogram import Router, Bot
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="common_handler")

# رابط تواصل الدعم الفني
SUPPORT_USERNAME = "@Tec_store"
SUPPORT_URL      = "https://t.me/Tec_store"


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()          # ينظّف أي حالة عالقة (مثل waiting_for_receipt)
    user = message.from_user

    if not await check_subscription(bot, user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await message.answer(
        f"👋 <b>أهلاً {user.full_name}!</b>\n\n"
        f"مرحبًا في <b>TEC STORE</b> — متجرك الموثوق لاشتراكات التطبيقات والمنصات 🛍️\n\n"
        f"<b>ما اقدر أساعدك فيه:</b>\n"
        f"🛒 /menu — تصفح خدماتنا وأسعارها\n"
        f"🆘 /help — التواصل مع الدعم الفني\n"
        f"💬 محادثة ذكية — اكتب مباشرة\n"
        f"🎨 /generate — توليد صور بالذكاء الاصطناعي\n\n"
        f"<i>تحت أمرك دايماً ✅</i>"
    )


@router.message(Command("help"))
async def cmd_help(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()          # ينظّف أي حالة عالقة
    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await message.answer(
        "🆘 <b>الدعم الفني — TEC STORE</b>\n\n"
        f"للتواصل المباشر مع فريق الدعم:\n"
        f"👤 <a href='{SUPPORT_URL}'>{SUPPORT_USERNAME}</a>\n\n"
        f"<b>أوقات الدعم:</b> يومياً من 8 صباحاً حتى 12 منتصف الليل\n\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"<b>أوامر البوت:</b>\n"
        f"🛒 /menu — قائمة الخدمات والأسعار\n"
        f"💬 محادثة — اكتب أي شيء مباشرة\n"
        f"🎨 /generate — توليد صور\n"
        f"🔄 /reset — مسح سجل المحادثة\n\n"
        f"<i>نسعد بخدمتك دايماً 🌟</i>",
        disable_web_page_preview=True,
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
        f"✅ <b>تم التحقق بنجاح!</b>\n\n"
        f"أهلاً <b>{callback.from_user.full_name}</b> — وش اقدر أخدمك فيه؟\n\n"
        f"🛒 /menu لعرض خدماتنا وأسعارها"
    )
