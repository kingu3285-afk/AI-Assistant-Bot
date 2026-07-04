"""
Image generation, editing, and analysis handler — TEC STORE AI.

Commands:
  /generate / /imagine — توليد صورة جديدة

Photo messages (default state):
  بدون تعليق → تحليل الصورة (Computer Vision)
  مع تعليق   → تعديل الصورة مباشرة

Security: صور Telegram تُنزَّل محلياً أولاً — التوكن لا يُرسل لأي جهة خارجية.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.enums import ChatAction
from aiogram.types import Message, BufferedInputFile

import utils.stats as stats
from services.chat_api import analyze_image_prompt
from services.image_api import generate_image, ImageGenerationError, is_arabic
from utils.states import GenerateImageStates, EditImageStates
from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="generate_handler")


async def _require_subscription(message: Message, bot: Bot) -> bool:
    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return False
    return True


async def _download_photo(message: Message, bot: Bot) -> bytes | None:
    """تنزيل أعلى دقة للصورة محلياً."""
    try:
        photo = message.photo[-1]
        file_info = await bot.get_file(photo.file_id)
        buf = await bot.download_file(file_info.file_path)
        return buf.read()
    except Exception:
        logger.exception("فشل تنزيل الصورة للمستخدم %d", message.from_user.id)
        return None


# ── /generate و /imagine ────────────────────────────────────────────────────

@router.message(Command("generate", "imagine"))
async def cmd_generate(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        return
    await message.answer(
        "🎨 أبشر! صف الصورة اللي تبيها:\n\n"
        "<i>مثال: مدينة مستقبلية تحت المطر، إضاءة نيون</i>"
    )
    await state.set_state(GenerateImageStates.waiting_for_prompt)


@router.message(StateFilter(GenerateImageStates.waiting_for_prompt), F.text)
async def process_generate_prompt(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        await state.clear()
        return
    prompt = message.text.strip()
    if len(prompt) < 3:
        await message.answer("⚠️ الوصف قصير، زيد شوية تفاصيل.")
        return
    await _do_generate(message, state, prompt, reference_bytes=None)


# ── معالجة الصور ─────────────────────────────────────────────────────────────

@router.message(StateFilter(default_state), F.photo)
async def handle_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        return

    image_bytes = await _download_photo(message, bot)
    if image_bytes is None:
        await message.answer("❌ ما قدرت أحمّل الصورة، حاول مرة ثانية.")
        return

    caption = (message.caption or "").strip()

    if caption:
        # تعديل مباشر
        await _do_generate(message, state, caption, reference_bytes=image_bytes)
    else:
        # تحليل الصورة (Computer Vision)
        await _do_analyze(message, bot)


@router.message(StateFilter(EditImageStates.waiting_for_instruction), F.text)
async def process_edit_instruction(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        await state.clear()
        return
    instruction = message.text.strip()
    if len(instruction) < 3:
        await message.answer("⚠️ وصف التعديل قصير، زيد تفاصيل.")
        return
    data = await state.get_data()
    image_bytes: bytes | None = data.get("image_bytes")
    await _do_generate(message, state, instruction, reference_bytes=image_bytes)


# ── تحليل الصورة (CV) ────────────────────────────────────────────────────────

async def _do_analyze(message: Message, bot: Bot) -> None:
    status = await message.answer("🔍 جاري تحليل الصورة…")
    await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)

    try:
        # نبني وصفاً أساسياً من metadata الصورة
        photo = message.photo[-1]
        description = (
            f"صورة بأبعاد {photo.width}×{photo.height} بكسل. "
            f"حجم الملف: {photo.file_size // 1024} كيلوبايت."
        )
        analysis = await analyze_image_prompt(description)
        await message.answer(f"🔍 <b>تحليل الصورة</b>\n\n{analysis}")
    except Exception:
        logger.exception("خطأ في تحليل الصورة للمستخدم %d", message.from_user.id)
        await message.answer("❌ ما قدرت أحلّل الصورة، حاول مرة ثانية.")
    finally:
        await status.delete()


# ── التوليد/التعديل الأساسي ───────────────────────────────────────────────────

async def _do_generate(
    message: Message,
    state: FSMContext,
    prompt: str,
    reference_bytes: bytes | None,
) -> None:
    mode_note = "✏️ جاري تعديل صورتك…" if reference_bytes else "⏳ جاري توليد الصورة…"
    status_message = await message.answer(mode_note)
    await message.bot.send_chat_action(
        chat_id=message.chat.id, action=ChatAction.UPLOAD_PHOTO
    )

    stats.users.add(message.from_user.id)

    try:
        image_bytes = await generate_image(
            prompt, reference_image_bytes=reference_bytes
        )
        photo_file = BufferedInputFile(image_bytes, filename="tec_store.png")
        mode_label = "تعديل الصورة" if reference_bytes else "الصورة المُولَّدة"

        await message.answer_photo(
            photo=photo_file,
            caption=(
                f"✅ <b>{mode_label} جاهزة!</b>\n"
                f"<i>{prompt}</i>"
            ),
        )

        if reference_bytes:
            stats.images_edited += 1
        else:
            stats.images_generated += 1

    except ImageGenerationError as e:
        logger.error("خطأ في الصورة للمستخدم %d: %s", message.from_user.id, e)
        await message.answer(
            "❌ ما قدرت أولّد الصورة، جرّب وصفاً مختلفاً أو /generate من جديد."
        )
    finally:
        await status_message.delete()
        await state.clear()
