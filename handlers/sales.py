"""
Sales handler — TEC STORE
/menu  → قائمة الخدمات والأسعار (Inline Buttons)
service callback → تفاصيل الدفع + تعيين حالة انتظار الإيصال
receipt photo    → تأكيد فوري للعميل + إشعار Admin
"""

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
from utils.states import SalesStates
from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="sales_handler")

# رسالة توجيه عندما يرسل المستخدم شيئاً غير صورة أثناء انتظار الإيصال
_AWAITING_RECEIPT_HINT = (
    "📸 <b>انتظر منك صورة الإيصال</b> فقط.\n\n"
    "بعد تحويل المبلغ، أرسل صورة إيصال الحوالة وسأجهّز طلبك فوراً.\n\n"
    "💡 إذا بغيت تغيير الخدمة أو تلغي: /menu"
)

# ── بيانات الخدمات ─────────────────────────────────────────────────────────────
# key: (اسم العرض, السعر)
SERVICES: dict[str, tuple[str, str]] = {
    "chatgpt_plus": ("ChatGPT Plus",      "5,000"),
    "youtube":      ("YouTube Premium",   "4,000"),
    "gemini_pro":   ("Gemini Pro",        "7,000"),
    "gemini_plus":  ("Gemini Plus",       "3,700"),
    "shahid_vip":   ("شاهد VIP",          "4,000"),
    "netflix_4k":   ("Netflix 4K Premium","3,700"),
}

JAIB_NUMBER   = "736108577"
KURIMI_NUMBER = "3080105141"


# ── لوحة مفاتيح القائمة ────────────────────────────────────────────────────────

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


# ── /menu ──────────────────────────────────────────────────────────────────────

@router.message(Command("menu"))
async def cmd_menu(message: Message, bot: Bot) -> None:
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

    # احفظ الاختيار في الـ state
    await state.update_data(selected_service=name, selected_price=price)
    await state.set_state(SalesStates.waiting_for_receipt)

    await callback.message.edit_text(
        f"✅ <b>اختيار ممتاز!</b>\n\n"
        f"📦 الخدمة: <b>{name}</b>\n"
        f"💰 قيمة الاشتراك: <b>{price} ريال يمني</b>\n\n"
        f"تقدر تحوّل المبلغ عبر:\n"
        f"• <b>محفظة جيب (Jaib Wallet):</b> <code>{JAIB_NUMBER}</code>\n"
        f"• <b>إيداع كريمي (Kurimi):</b> <code>{KURIMI_NUMBER}</code>\n\n"
        f"📸 بعد التحويل، <b>أرسل صورة الإيصال هنا</b> عشان أجهز لك "
        f"الطلب فوراً.\n"
        f"⏱ مدة التفعيل: ساعة إلى 24 ساعة."
    )
    await callback.answer()


# ── مخرج الطوارئ: /menu أثناء انتظار الإيصال ─────────────────────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt), Command("menu"))
async def cancel_receipt_via_menu(message: Message, state: FSMContext, bot: Bot) -> None:
    """يسمح للمستخدم بتغيير الخدمة أو الإلغاء دون أن يعلق في الحالة."""
    await state.clear()
    await message.answer(
        "↩️ <b>تم إلغاء الطلب الحالي.</b>\n\n"
        "🛒 اختر الخدمة اللي تبغاها 👇",
        reply_markup=_menu_keyboard(),
    )


# ── أي رسالة غير صورة أثناء انتظار الإيصال ────────────────────────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt))
async def non_photo_during_receipt(message: Message) -> None:
    """يوجّه المستخدم لإرسال صورة بدلاً من النص أو الملفات."""
    await message.reply(_AWAITING_RECEIPT_HINT)


# ── استقبال الإيصال ────────────────────────────────────────────────────────────

@router.message(StateFilter(SalesStates.waiting_for_receipt), F.photo)
async def receipt_received(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    service_name = data.get("selected_service", "غير محدد")
    price        = data.get("selected_price",    "—")
    user         = message.from_user

    # ① رد فوري على العميل
    await message.reply(
        "✅ <b>وصلت يا بطل!</b>\n\n"
        "جاري التأكد من الحوالة وتفعيل اشتراكك في أقرب وقت! 🚀\n\n"
        "<i>سيتواصل معك فريق TEC STORE خلال ساعة إلى 24 ساعة.</i>"
    )

    # ② إشعار Admin بالطلب الجديد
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
            f"للرد على العميل مباشرة: {user_link}"
        )
        try:
            await bot.send_message(ADMIN_ID, admin_text, disable_web_page_preview=True)
            # أعد إرسال صورة الإيصال للأدمن
            photo_file_id = message.photo[-1].file_id
            await bot.send_photo(
                ADMIN_ID,
                photo_file_id,
                caption=f"📄 إيصال: {service_name} | {user.full_name} (ID: {user.id})",
            )
        except Exception:
            logger.exception("فشل إرسال إشعار Admin للطلب الجديد.")

    # ③ أعد الـ state للوضع الطبيعي
    await state.clear()
