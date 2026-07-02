"""
Image generation & editing handler.

Commands:
  /generate  — prompts the user for a description, then generates an image
  /imagine   — alias for /generate

Photo messages:
  If the user includes a caption → treat caption as the edit instruction immediately.
  If no caption → enter EditImageStates.waiting_for_instruction and ask for one.
"""

import logging

from aiogram import Router, F, Bot
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.enums import ChatAction
from aiogram.types import Message, BufferedInputFile

import utils.stats as stats
from config import BOT_TOKEN
from services.image_api import generate_image, ImageGenerationError, is_arabic
from utils.states import GenerateImageStates, EditImageStates
from utils.subscription import (
    check_subscription,
    get_subscription_keyboard,
    SUBSCRIPTION_MESSAGE,
)

logger = logging.getLogger(__name__)
router = Router(name="generate_handler")

# Telegram CDN URL template for downloading files
_TELEGRAM_FILE_URL = "https://api.telegram.org/file/bot{token}/{path}"


async def _require_subscription(message: Message, bot: Bot) -> bool:
    if not await check_subscription(bot, message.from_user.id):
        await message.answer(
            SUBSCRIPTION_MESSAGE,
            reply_markup=get_subscription_keyboard(),
            disable_web_page_preview=True,
        )
        return False
    return True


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

    await _do_generate(message, state, prompt, reference_url=None)


# ── Photo editing ──────────────────────────────────────────────────────────────

@router.message(StateFilter(default_state), F.photo)
async def handle_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    """User sent a photo in default state — start the editing flow."""
    if not await _require_subscription(message, bot):
        return

    # Get the highest-resolution version of the photo
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    telegram_url = _TELEGRAM_FILE_URL.format(
        token=BOT_TOKEN, path=file_info.file_path
    )

    caption = (message.caption or "").strip()

    if caption:
        # Caption was provided inline — edit immediately
        await _do_generate(message, state, caption, reference_url=telegram_url)
    else:
        # No caption — ask for editing instruction
        await state.update_data(telegram_image_url=telegram_url)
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
    telegram_url = data.get("telegram_image_url")
    await _do_generate(message, state, instruction, reference_url=telegram_url)


# ── Shared generation logic ────────────────────────────────────────────────────

async def _do_generate(
    message: Message,
    state: FSMContext,
    prompt: str,
    reference_url: str | None,
) -> None:
    lang_note = "🌐 تم اكتشاف وصف عربي وسيتم معالجته تلقائياً." if is_arabic(prompt) else ""
    mode_note = "✏️ جاري تعديل صورتك…" if reference_url else "⏳ جاري توليد الصورة…"
    status_text = f"{mode_note}{chr(10) + lang_note if lang_note else ''}"

    status_message = await message.answer(status_text)
    await message.bot.send_chat_action(
        chat_id=message.chat.id, action=ChatAction.UPLOAD_PHOTO
    )

    stats.users.add(message.from_user.id)

    try:
        image_bytes = await generate_image(
            prompt, reference_image_url=reference_url
        )
        photo_file = BufferedInputFile(image_bytes, filename="artify_ai.png")

        mode_label = "تعديل الصورة" if reference_url else "الصورة المولّدة"
        await message.answer_photo(
            photo=photo_file,
            caption=(
                f"✅ <b>{mode_label} جاهزة!</b>\n\n"
                f"📝 <i>{prompt}</i>\n\n"
                "لتوليد صورة جديدة: /generate\n"
                "لتعديل هذه الصورة: أرسلها مجدداً مع وصف التعديل"
            ),
        )

        if reference_url:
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
