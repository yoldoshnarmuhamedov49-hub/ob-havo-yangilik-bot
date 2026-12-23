"""Yangiliklar bo‘limi handlerlari."""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import safe_answer
from bot.keyboards.inline import news_categories_keyboard
from database.repository import Repository
from services.news_service import NewsService, format_news_item
from utils.constants import BTN_NEWS, NEWS_CATEGORIES, parse_bool

logger = logging.getLogger(__name__)
router = Router(name="news")


async def _news_enabled(repo: Repository) -> bool:
    settings = await repo.get_bot_settings()
    return bool(parse_bool(settings.get("news_enabled", 1)))


@router.message(F.text == BTN_NEWS)
async def news_menu_handler(message: Message, state: object, repo: Repository) -> None:
    await state.clear()  # type: ignore[attr-defined]
    if not await _news_enabled(repo):
        await safe_answer(message, "ℹ️ Yangiliklar bo‘limi administrator tomonidan vaqtincha o‘chirilgan.")
        return
    await safe_answer(
        message,
        "📰 <b>Yangiliklar</b>\n\nTurkumni tanlang — so‘nggi yangiliklar o‘zbek tilida taqdim etiladi:",
        reply_markup=news_categories_keyboard(),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data.startswith("news:cat:"))
async def news_category_callback(callback: CallbackQuery, news_service: NewsService, repo: Repository) -> None:
    if not await _news_enabled(repo):
        await callback.answer("Yangiliklar bo‘limi vaqtincha o‘chirilgan.", show_alert=True)
        return
    category = (callback.data or "").split(":", 2)[2] if callback.data else ""
    if category not in NEWS_CATEGORIES:
        await callback.answer("Noma’lum turkum.", show_alert=True)
        return
    await callback.answer("⏳ Yangiliklar yuklanmoqda...")
    try:
        items = await news_service.get_latest(category, limit=5)
    except Exception as exc:  # pragma: no cover - himoya
        logger.warning("Yangiliklarni olishda xato: %s", type(exc).__name__)
        await safe_answer(
            callback.message,
            "⚠️ Yangiliklarni hozircha olib bo‘lmadi. Iltimos, birozdan so‘ng qayta urinib ko‘ring.",
            reply_markup=news_categories_keyboard(),
        )
        return
    if not items:
        await safe_answer(
            callback.message,
            f"{NEWS_CATEGORIES[category]} turkumida hozircha yangiliklar topilmadi.\n"
            "Birozdan so‘ng «🔄 Yangiliklarni yangilash» tugmasini bosing.",
            reply_markup=news_categories_keyboard(),
        )
        return
    seen_ids: set[int] = set()
    sent = 0
    for item in items:
        item_id = int(item.get("id") or 0)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        text, markup = format_news_item(item)
        await safe_answer(callback.message, text, reply_markup=markup, disable_web_page_preview=True)
        sent += 1
        if sent >= 5:
            break
    if sent == 0:
        await safe_answer(
            callback.message,
            "ℹ️ Bu turkumda yangi materiallar topilmadi.",
            reply_markup=news_categories_keyboard(),
        )


@router.callback_query(F.data == "news:refresh")
async def news_refresh_callback(callback: CallbackQuery, news_service: NewsService, repo: Repository) -> None:
    if not await _news_enabled(repo):
        await callback.answer("Yangiliklar bo‘limi vaqtincha o‘chirilgan.", show_alert=True)
        return
    await callback.answer("⏳ Yangilash boshlandi...")
    try:
        result = await news_service.fetch_all(deliver=False)
    except Exception as exc:  # pragma: no cover - himoya
        logger.warning("Yangiliklarni yangilashda xato: %s", type(exc).__name__)
        await safe_answer(
            callback.message,
            "⚠️ Yangiliklarni yangilab bo‘lmadi. Keyinroq qayta urinib ko‘ring.",
            reply_markup=news_categories_keyboard(),
        )
        return
    await safe_answer(
        callback.message,
        f"✅ <b>Yangiliklar yangilandi</b>\n"
        f"📡 Tekshirilgan manbalar: {result['sources']} ta\n"
        f"🆕 Yangi materiallar: {result['new']} ta\n"
        f"🌐 O‘zbekchaga tarjima qilindi: {result['translated']} ta\n"
        f"⚠️ Xatoli manbalar: {len(result['errors'])} ta",
        reply_markup=news_categories_keyboard(),
        disable_web_page_preview=True,
    )
