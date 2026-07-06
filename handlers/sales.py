"""
Sales handler — TEC STORE
/menu  → قائمة الخدمات والأسعار (Inline Buttons)
service callback → تفاصيل الدفع + زر إلغاء + تعيين حالة انتظار الإيصال
receipt photo    → تأكيد فوري للعميل + إشعار Admin

منطق waiting_for_receipt:
  - صورة       → معالجة الإيصال
  - نص إلغاء  → خروج فوري + تأكيد الإلغاء
  - نص عادي   → خروج من الحالة + رد ذكي كمحادثة طبيعية
  - /menu      → خروج + إعادة عرض القائمة
  - زر إلغاء  → خروج فوري + تأكيد
"""

import asyncio
import logging

from aiogram import Router, Bot, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from config import ADMIN_ID
from services.chat_api import generate_reply
from utils.states import SalesStates
from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="sales_handler")

# ── بيانات الخدمات ─────────────────────────────────────────────────────────────
SERVICES: dict[str, tuple[str, str]] = {
    "chatgpt_plus": ("ChatGPT Plus",       "5,000"),
    "youtube":      ("YouTube Premium",    "4,000"),
    "gemini_pro":   ("Gemini Pro",         "7,000"),
    "gemini_plus":  ("Gemini Plus",        "3,700"),
    "shahid_vip":   ("شاهد VIP",           "4,000"),
    "netflix_4k":   ("Netflix 4K Premium", "3,700"),
}

JAIB_NUMBER   = "736108577"
KURIMI_NUMBER = "3080105141"

# كلمات تُشير لرغبة الإلغاء أو التراجع
_CANCEL_KEYWORDS = {
    "إلغاء", "الغاء", "تراجع", "تراجعت", "كنسل", "لا", "مو",
    "cancel", "stop", "back", "quit", "exit", "وقف", "رجع", "رجوع",
    "اوقف", "أوقف", "بطل", "بطّل",
}


# ── لوحات المفاتيح ─────────────────────────────────────────────────────────────

def _menu_keyboard() -> InlineKeyboardMarkup:
    """زر لكل خدمة يعرض الاسم والسعر."""
    rows = [
        [InlineKeyboardButton(
            text=f"{name}  —  {price} ﷼",
            callback_data=f"svc:{key}",
        )]
        for key, (name, price) in SERVICES.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _payment_keyboard() -> InlineKeyboardMarkup:
    """زر إلغاء يظهر أسفل رسالة تفاصيل الدفع مباشرة."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❌  إلغاء الطلب", callback_data="cancel_receipt"),
    ]])


# ── /menu ──────────────────────────────────────────────────────────────────────

@router.message(Command("menu"))
async def cmd_menu(message: Message, bot: Bot, state: FSMContext) -> None:
    # ينظّف أي حالة انتظار إيصال عالقة
    await state.clear()

    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return

    await message.answer(
        "🛒 <b>قائمة خدمات TEC STORE</b>\n\n"
        "اختر الخدمة اللي تبغاها وسأرسل لك تفاصيل الدفع فوراً 👇",
        reply_markup=_menu_keyboard(),
    )


# ── Callback: اختيار خدمة ─────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("svc:"))
async def callback_service(callback: CallbackQuery, state: FSMContext) -> None:
    key = callback.data.split(":", 1)[1]
    service = SERVICES.get(key)

    if not service:
        await callback.answer("⚠️ خدمة غير موجودة، حاول مرة ثانية.")
        return

    name, price = service

    await state.update_data(selected_service=name, selected_price=price)
    await state.set_state(SalesStates.waiting_for_receipt)

    await callback.message.edit_text(
        f"✅ <b>اختيار ممتاز!</b>\n\n"
        f"📦 الخدمة: <b>{name}</b>\n"
        f"💰 قيمة الاشتراك: <b>{price} ريال يمني</b>\n\n"
        f"تقدر تحوّل المبلغ عبر:\n"
        f"• <b>محفظة جيب (Jaib Wallet):</b> <code>{JAIB_NUMBER}</code>\n"
        f"• <b>إيداع كريمي (Kurimi):</b> <code>{KURIMI_NUMBER}</code>\n\n"
        f"📸 بعد التحويل، <b>أرسل صورة الإيصال هنا</b> وسأجهّز طلبك فوراً.\n"
        f"⏱ مدة التفعيل: ساعة إلى 24 ساعة.",
        reply_markup=_payment_keyboard(),   # ← زر إلغاء مباشرة تحت الرسالة
    )
    await callback.answer()


# ── Callback: زر "إلغاء الطلب" ────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "cancel_receipt")
async def callback_cancel_receipt(callback: CallbackQuery, state: FSMContext) -> None:
    """ضغطة زر الإلغاء — ينهي حالة الانتظار فوراً."""
    await state.clear()
    await callback.message.edit_text(
        "↩️ <b>تم إلغاء الطلب.</b>\n\n"
        "كيف أقدر أساعدك بشيء ثاني؟ 😊\n"
        "اضغط /menu لعرض القائمة مجدداً."
    )
    await callback.answer("تم الإلغاء ✅")


# ── استقبال الإيصال (صورة) ────────────────────────────────────────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt), F.photo)
async def receipt_received(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    service_name = data.get("selected_service", "غير محدد")
    price        = data.get("selected_price",    "—")
    user         = message.from_user

    # أعد الـ state للوضع الطبيعي أولاً
    await state.clear()

    # ① رد فوري على العميل
    await message.reply(
        "✅ <b>وصلت يا بطل!</b>\n\n"
        "جاري التأكد من الحوالة وتفعيل اشتراكك في أقرب وقت! 🚀\n\n"
        "<i>سيتواصل معك فريق TEC STORE خلال ساعة إلى 24 ساعة.</i>"
    )

    # ② إشعار Admin
    if ADMIN_ID:
        username  = f"@{user.username}" if user.username else "لا يوجد"
        user_link = f'<a href="tg://user?id={user.id}">{user.full_name}</a>'
        admin_text = (
            f"🆕 <b>طلب جديد — TEC STORE</b>\n\n"
            f"👤 العميل: {user_link}\n"
            f"🆔 ID: <code>{user.id}</code>\n"
            f"📱 يوزر: {username}\n\n"
            f"📦 الخدمة: <b>{service_name}</b>\n"
            f"💰 المبلغ: <b>{price} ريال يمني</b>\n\n"
            f"📸 <b>الإيصال مرفق أدناه ⬇️</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"للرد على العميل: {user_link}"
        )
        try:
            await bot.send_message(ADMIN_ID, admin_text, disable_web_page_preview=True)
            await bot.send_photo(
                ADMIN_ID,
                message.photo[-1].file_id,
                caption=f"📄 إيصال: {service_name} | {user.full_name} (ID: {user.id})",
            )
        except Exception:
            logger.exception("فشل إرسال إشعار Admin.")


# ── نص أثناء انتظار الإيصال — منطق ذكي ───────────────────────────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt), F.text)
async def text_during_receipt(message: Message, state: FSMContext, bot: Bot) -> None:
    """
    لا يعيد نفس الجملة التحذيرية دائماً.
    - كلمات الإلغاء → إنهاء + تأكيد
    - أي نص آخر    → خروج من الحالة + رد ذكي كمحادثة طبيعية
    """
    text = (message.text or "").strip()
    words = set(text.lower().replace("،", " ").replace(".", " ").split())

    # ── حالة الإلغاء ──────────────────────────────────────────────────────────
    if words & _CANCEL_KEYWORDS:
        await state.clear()
        await message.reply(
            "↩️ <b>تم إلغاء طلب الإيصال.</b>\n\n"
            "كيف أقدر أساعدك بشيء ثاني؟ 😊"
        )
        return

    # ── نص عادي: أنهِ الحالة ثم رد كمحادثة طبيعية ───────────────────────────
    await state.clear()

    # أرسل "يكتب..." ريثما تصل الإجابة
    await bot.send_chat_action(message.chat.id, "typing")

    history = [{"role": "user", "content": text}]
    try:
        reply = await asyncio.wait_for(generate_reply(history), timeout=20)
    except asyncio.TimeoutError:
        reply = "أبشر، في أي خدمة؟ 😊"
    except Exception:
        logger.exception("text_during_receipt: generate_reply error")
        reply = "أبشر، في أي خدمة؟ 😊"

    await message.reply(reply)


# ── رسائل غير نصية أثناء انتظار الإيصال (ملفات، استيكرات…) ──────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt))
async def other_during_receipt(message: Message, state: FSMContext) -> None:
    """
    للملفات والاستيكرات وغيرها: أنهِ الحالة وأعلم المستخدم بلطف.
    """
    await state.clear()
    await message.reply(
        "📸 كنت أنتظر صورة الإيصال، لكن لا بأس!\n"
        "تم إلغاء الطلب. اضغط /menu إذا بغيت تكمل الشراء. 😊"
    )
