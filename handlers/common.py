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
        f"👋 أهلاً <b>{user.full_name}</b>! أنا <b>Artify AI</b> 🎨\n\n"
        "مساعدك الذكي القادر على:\n"
        "• <b>الدردشة</b> — فقط تحدث معي بشكل طبيعي!\n"
        "• <b>توليد الصور</b> — /generate أو /imagine\n"
        "• <b>تعديل الصور</b> — أرسل أي صورة وأخبرني كيف تريدها!\n"
        "• <b>مساعدة شاملة</b> — أسئلة، معلومات، ترجمة وأكثر\n\n"
        "ℹ️ /help لمزيد من التفاصيل | /reset لمسح سجل المحادثة"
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
        "📖 <b>كيف أستخدم Artify AI؟</b>\n\n"
        "<b>💬 المحادثة الذكية:</b>\n"
        "اكتب أي شيء وسأرد بشكل طبيعي — أسئلة، نكت، ترجمة، معلومات… الكل!\n\n"
        "<b>🎨 توليد الصور:</b>\n"
        "1️⃣ أرسل /generate أو /imagine\n"
        "2️⃣ صف الصورة بالعربية أو الإنجليزية\n"
        "3️⃣ انتظر قليلاً وستصلك الصورة ✅\n\n"
        "<i>مثال: برج خيالي على شاطئ غروب الشمس، جودة سينمائية</i>\n\n"
        "<b>✏️ تعديل الصور:</b>\n"
        "أرسل أي صورة مع وصف للتعديل في التعليق مباشرةً،\n"
        "أو أرسل الصورة أولاً ثم اكتب التعديل المطلوب.\n\n"
        "<b>🔄 الأوامر:</b>\n"
        "/reset — مسح سجل المحادثة والبدء من جديد\n"
        "/help — هذه الرسالة"
    )


@router.callback_query(lambda c: c.data == "check_subscription")
async def callback_check_subscription(callback: CallbackQuery, bot: Bot) -> None:
    await callback.answer("جاري التحقق من اشتراكك...")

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
        f"أهلاً <b>{callback.from_user.full_name}</b> 🎨\n\n"
        "ابدأ بالكتابة أو اضغط /help لمعرفة ما أستطيع فعله!"
    )
