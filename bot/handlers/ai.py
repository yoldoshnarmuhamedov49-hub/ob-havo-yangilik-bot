"""Meteora AI suhbatdosh handlerlari."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import ensure_location, safe_answer
from bot.keyboards.inline import ai_chat_keyboard
from bot.keyboards.main_menu import main_menu_keyboard
from bot.states import AIChatStates
from database.repository import Repository
from services.ai_service import AIService
from utils.constants import ALL_MENU_TEXTS, BTN_AI, BTN_CANCEL
from utils.helpers import esc

logger = logging.getLogger(__name__)
router = Router(name="ai")

AI_INTRO = (
    "🤖 <b>Meteora AI — ob-havo bo‘yicha suhbatdosh</b>\n\n"
    "Menga oddiy tilda savol bering, masalan:\n"
    "• «Ertaga yomg‘ir yog‘adimi?»\n"
    "• «Qor yog‘adimi?»\n"
    "• «Nima kiyish kerak?»\n"
    "• «Samarqandda havo qanday?»\n"
    "• «Havo sifati qanday?»\n\n"
    "Javoblar faqat haqiqiy ob-havo ma’lumotlariga asoslanadi. "
    "Suhbatni tugatish uchun «❌ Suhbatni tugatish» tugmasini bosing yoki menyu tugmalaridan foydalaning."
)


@router.message(F.text == BTN_AI)
async def ai_entry_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    user_id = message.from_user.id
    location = await ensure_location(message, state, repo, user_id)
    if not location:
        return
    await state.set_state(AIChatStates.active)
    await safe_answer(
        message,
        AI_INTRO + f"\n\n📍 Shahar: <b>{esc(location['city_name'])}</b>",
        reply_markup=ai_chat_keyboard(),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "ai:stop")
async def ai_stop_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    await state.clear()
    await callback.answer("Suhbat tugatildi")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    is_admin = await repo.is_admin(callback.from_user.id)
    await safe_answer(
        callback.message,
        "✅ Meteora AI bilan suhbat tugatildi. 🏠 Asosiy menyu",
        reply_markup=main_menu_keyboard(is_admin),
    )


@router.message(AIChatStates.active, F.text, ~F.text.in_(ALL_MENU_TEXTS))
async def ai_chat_message_handler(
    message: Message,
    state: Any,
    repo: Repository,
    ai_service: AIService,
    bot: Bot,
) -> None:
    text = (message.text or "").strip()
    user_id = message.from_user.id
    if text == BTN_CANCEL or text.lower() in {"chiqish", "stop", "bekor qilish", "tugatish"}:
        await state.clear()
        is_admin = await repo.is_admin(user_id)
        await safe_answer(message, "✅ Suhbat tugatildi.", reply_markup=main_menu_keyboard(is_admin))
        return
    if not text:
        await safe_answer(message, "✍️ Iltimos, savolingizni matn ko‘rinishida yozing.")
        return
    location = await repo.get_user_location(user_id)
    if not location:
        await state.clear()
        await ensure_location(message, state, repo, user_id)
        return
    user_settings = await repo.get_user_settings(user_id)
    try:
        await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    except Exception:
        pass
    try:
        answer = await ai_service.answer(user_id, text, location, user_settings)
    except Exception as exc:  # pragma: no cover - himoya
        logger.exception("Meteora AI javobida kutilmagan xato: %s", type(exc).__name__)
        answer = (
            "⚠️ Savolga javob tayyorlashda kutilmagan xatolik yuz berdi.\n"
            "Boshqa bo‘limlar avvalgidek ishlaydi; iltimos, birozdan so‘ng qayta urinib ko‘ring."
        )
    await safe_answer(message, answer, disable_web_page_preview=True)
