"""
Image generation & editing handler.

Commands:
  /generate  — prompts the user for a description, then generates an image
  /imagine   — alias for /generate

Photo messages (in default state):
  Caption present → treat it as the edit instruction immediately.
  No caption      → enter EditImageStates.waiting_for_instruction.

Security note: Telegram photo bytes are downloaded server-side and passed
directly to the image service.  The bot token is never sent to any external
party.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.enums import ChatAction
from aiogram.types import Message, BufferedInputFile

import utils.stats as stats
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
    """Download the highest-resolution photo from a message. Returns None on failure."""
    try:
        photo = message.photo[-1]
        file_info = await bot.get_file(photo.file_id)
        buf = await bot.download_file(file_info.file_path)
        return buf.read()
    except Exception:
        logger.exception("Failed to download photo for user %d", message.from_user.id)
        return None


# ── /generate and /imagine ─────────────────────────────────────────────────────

@router.message(Command("generate", "imagine"))
async def cmd_generate(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        return
    await message.answer(
        "🎨 رائع! أرسل لي وصفاً للصورة التي تريد توليدها.\n\n"
        "<i>مثال: مدينة مستقبلية تحت المطر، إضاءة نيون، جودة سينمائية</i>\n\n"
        "💡 يمكنك الكتابة بالعربية أو الإنجليزية!"
    )
    await state.set_state(GenerateImageStates.waiting_for_prompt)


@router.message(StateFilter(GenerateImageStates.waiting_for_prompt), F.text)
async def process_generate_prompt(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        await state.clear()
        return
    prompt = message.text.strip()
    if len(prompt) < 3:
        await message.answer("⚠️ الوصف قصير جداً. أرسل على الأقل 3 أحرف.")
        return
    await _do_generate(message, state, prompt, reference_bytes=None)


# ── Photo editing ──────────────────────────────────────────────────────────────

@router.message(StateFilter(default_state), F.photo)
async def handle_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    """User sent a photo — start the editing flow."""
    if not await _require_subscription(message, bot):
        return

    image_bytes = await _download_photo(message, bot)
    if image_bytes is None:
        await message.answer("❌ تعذّر تحميل الصورة. حاول مجدداً.")
        return

    caption = (message.caption or "").strip()
    if caption:
        # Caption provided inline — edit immediately
        await _do_generate(message, state, caption, reference_bytes=image_bytes)
    else:
        # No caption — store bytes in FSM state and ask for instruction
        await state.update_data(image_bytes=image_bytes)
        await state.set_state(EditImageStates.waiting_for_instruction)
        await message.answer(
            "✏️ وصلتني الصورة! الآن أخبرني ماذا تريد أن أفعل بها:\n\n"
            "<i>مثال: حوّلها إلى رسمة أنيمي / أضف تأثير الضباب / غيّر الخلفية إلى غروب الشمس</i>"
        )


@router.message(StateFilter(EditImageStates.waiting_for_instruction), F.text)
async def process_edit_instruction(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await _require_subscription(message, bot):
        await state.clear()
        return
    instruction = message.text.strip()
    if len(instruction) < 3:
        await message.answer("⚠️ وصف التعديل قصير جداً. أرسل على الأقل 3 أحرف.")
        return
    data = await state.get_data()
    image_bytes: bytes | None = data.get("image_bytes")
    await _do_generate(message, state, instruction, reference_bytes=image_bytes)


# ── Shared generation logic ────────────────────────────────────────────────────

async def _do_generate(
    message: Message,
    state: FSMContext,
    prompt: str,
    reference_bytes: bytes | None,
) -> None:
    lang_note = "🌐 تم اكتشاف وصف عربي وسيتم معالجته تلقائياً." if is_arabic(prompt) else ""
    mode_note = "✏️ جاري تعديل صورتك…" if reference_bytes else "⏳ جاري توليد الصورة…"
    status_text = f"{mode_note}{chr(10) + lang_note if lang_note else ''}"

    status_message = await message.answer(status_text)
    await message.bot.send_chat_action(
        chat_id=message.chat.id, action=ChatAction.UPLOAD_PHOTO
    )

    stats.users.add(message.from_user.id)

    try:
        image_bytes = await generate_image(
            prompt, reference_image_bytes=reference_bytes
        )
        photo_file = BufferedInputFile(image_bytes, filename="artify_ai.png")
        mode_label = "تعديل الصورة" if reference_bytes else "الصورة المولّدة"

        await message.answer_photo(
            photo=photo_file,
            caption=(
                f"✅ <b>{mode_label} جاهزة!</b>\n\n"
                f"📝 <i>{prompt}</i>\n\n"
                "لتوليد صورة جديدة: /generate\n"
                "لتعديل هذه الصورة: أرسلها مجدداً مع وصف التعديل"
            ),
        )

        if reference_bytes:
            stats.images_edited += 1
        else:
            stats.images_generated += 1

    except ImageGenerationError as e:
        logger.error("Image error for user %d: %s", message.from_user.id, e)
        await message.answer(
            "❌ عذراً، حدث خطأ أثناء معالجة الصورة.\n"
            "حاول مرة أخرى بوصف مختلف أو أرسل /generate لبدء طلب جديد."
        )
    finally:
        await status_message.delete()
        await state.clear()
