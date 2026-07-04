"""
Admin handler — لوحة تحكم TEC STORE.
أوامر: /admin (إحصائيات), /broadcast (رسائل جماعية), /status (حالة النظام).
"""

import logging
import platform
import sys
from datetime import datetime, timezone

from aiogram import Router, Bot
from aiogram.filters import Command
from aiogram.types import Message

import utils.stats as stats
from config import ADMIN_ID

logger = logging.getLogger(__name__)
router = Router(name="admin_handler")

_start_time = datetime.now(timezone.utc)


def _is_admin(message: Message) -> bool:
    return message.from_user.id == ADMIN_ID


def _uptime() -> str:
    delta = datetime.now(timezone.utc) - _start_time
    h, rem = divmod(int(delta.total_seconds()), 3600)
    m, s = divmod(rem, 60)
    return f"{h}س {m}د {s}ث"


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not _is_admin(message):
        return
    await message.answer(
        "🛠 <b>لوحة تحكم TEC STORE</b>\n\n"
        f"🖼 الصور المُولَّدة: <b>{stats.images_generated}</b>\n"
        f"✏️ الصور المُعدَّلة: <b>{stats.images_edited}</b>\n"
        f"👥 المستخدمون النشطون: <b>{len(stats.users)}</b>\n"
        f"⏱ وقت التشغيل: <b>{_uptime()}</b>\n\n"
        "📢 /broadcast — رسالة جماعية\n"
        "📊 /status — حالة النظام"
    )


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    if not _is_admin(message):
        return
    await message.answer(
        "📊 <b>حالة النظام</b>\n\n"
        f"🟢 البوت: <b>يعمل</b>\n"
        f"⏱ وقت التشغيل: <b>{_uptime()}</b>\n"
        f"🐍 Python: <b>{sys.version.split()[0]}</b>\n"
        f"💻 النظام: <b>{platform.system()} {platform.release()}</b>\n"
        f"👥 المستخدمون: <b>{len(stats.users)}</b>"
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, bot: Bot) -> None:
    if not _is_admin(message):
        return

    text = message.text.removeprefix("/broadcast").strip()
    if not text:
        await message.answer(
            "⚠️ اكتب الرسالة بعد الأمر:\n"
            "<code>/broadcast نص الرسالة</code>"
        )
        return

    if not stats.users:
        await message.answer("⚠️ لا يوجد مستخدمون بعد.")
        return

    sent = failed = 0
    status = await message.answer(f"⏳ جاري الإرسال لـ {len(stats.users)} مستخدم…")

    for user_id in list(stats.users):
        try:
            await bot.send_message(
                user_id,
                f"📢 <b>TEC STORE:</b>\n\n{text}"
            )
            sent += 1
        except Exception:
            failed += 1

    await status.edit_text(
        f"✅ <b>اكتملت الإذاعة</b>\n"
        f"• أُرسلت: {sent}\n"
        f"• فشلت: {failed}"
    )
    logger.info("Broadcast: sent=%d failed=%d", sent, failed)
