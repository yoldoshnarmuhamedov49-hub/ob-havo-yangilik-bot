"""Handlerlar uchun umumiy yordamchi funksiyalar."""
from __future__ import annotations

import logging
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from bot.keyboards.inline import city_list_keyboard
from bot.keyboards.main_menu import location_request_keyboard
from bot.states import CityStates
from database.repository import Repository
from services.geocoding_service import GeocodingService
from utils.constants import parse_bool
from utils.helpers import esc, strip_html

logger = logging.getLogger(__name__)

NO_CITY_TEXT = "📍 Avval shahringizni tanlashingiz kerak."


async def safe_answer(target: Any, text: str, **kwargs: Any) -> Any:
    """HTML matnni yuboradi; format xatosida oddiy matnga o‘tkazadi."""
    try:
        return await target.answer(text, **kwargs)
    except TelegramBadRequest as exc:
        message = str(exc).lower()
        if "parse" in message or "entity" in message or "tag" in message:
            logger.warning("HTML formatlash xatosi, oddiy matnda yuborilmoqda")
            clean_kwargs = dict(kwargs)
            clean_kwargs.pop("disable_web_page_preview", None)
            return await target.answer(strip_html(text), **clean_kwargs)
        raise


async def safe_edit(callback: Any, text: str, reply_markup: Any = None) -> None:
    """Callback xabarini tahrirlaydi; turli xatolarni yumshoq qayta ishlaydi."""
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=True)
    except TelegramBadRequest as exc:
        error = str(exc).lower()
        if "message is not modified" in error:
            return
        if "parse" in error or "entity" in error or "tag" in error:
            try:
                await callback.message.edit_text(strip_html(text), reply_markup=reply_markup, disable_web_page_preview=True)
                return
            except Exception:
                pass
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass


async def prompt_city_selection(message: Message, state: Any, intro: str | None = None) -> None:
    """Shahar tanlash klaviaturasi va ro‘yxatini yuboradi, holatni o‘rnatadi."""
    await state.set_state(CityStates.waiting_city)
    text = intro or (
        "📍 <b>Shaharni tanlash</b>\n\n"
        "1) Shahar nomini shunchaki yozing (masalan: «Samarqand» yoki «Istanbul»).\n"
        "2) Yoki «📍 Joylashuvni yuborish» tugmasi bilan joylashuvingizni yuboring.\n"
        "3) Yoki quyidagi ro‘yxatdan tanlang."
    )
    await safe_answer(message, text, reply_markup=location_request_keyboard(), disable_web_page_preview=True)
    await safe_answer(
        message,
        "🇺🇿 <b>O‘zbekiston shaharlari</b> (yoki boshqa shahar nomini yozing):",
        reply_markup=city_list_keyboard(GeocodingService.uzbek_cities()),
        disable_web_page_preview=True,
    )


async def ensure_location(message: Message, state: Any, repo: Repository, user_id: int) -> dict[str, Any] | None:
    """Foydalanuvchi shahri mavjudligini ta’minlaydi; bo‘lmasa tanlashni taklif qiladi."""
    location = await repo.get_user_location(user_id)
    if location:
        return location
    await prompt_city_selection(
        message,
        state,
        "📍 Bu bo‘limdan foydalanish uchun avval shaharni tanlang.\n\n"
        "Shahar nomini yozing, joylashuvni yuboring yoki ro‘yxatdan tanlang:",
    )
    return None


async def sync_location_timezone(repo: Repository, user_id: int, location: dict[str, Any], forecast: dict[str, Any]) -> None:
    """Prognoz javobidagi vaqt mintaqasi bilan foydalanuvchi joylashuvini moslashtiradi."""
    tz_name = str(forecast.get("timezone") or "").strip()
    if not tz_name or tz_name == "auto":
        return
    if location.get("timezone") != tz_name:
        try:
            await repo.update_location_timezone(user_id, tz_name)
            location["timezone"] = tz_name
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Vaqt mintaqasini yangilab bo‘lmadi: %s", type(exc).__name__)


def settings_summary_text(settings: dict[str, Any], location: dict[str, Any] | None) -> str:
    """Sozlamalar bo‘limi sarlavha matni."""
    city = (location or {}).get("city_name") or "tanlanmagan"
    units_label = "Imperial (°F, milya/soat)" if settings.get("units") == "imperial" else "Metrik (°C, km/soat)"
    notify = "✅ Yoqilgan" if parse_bool(settings.get("notify_enabled", 1)) else "🔕 O‘chirilgan"
    lines = [
        "⚙️ <b>SOZLAMALAR</b>",
        "",
        f"📍 Shahar: <b>{esc(city)}</b>",
        f"📏 O‘lchov birliklari: {units_label}",
        f"🔔 Bildirishnomalar: {notify}",
        f"🌅 Kunlik hisobot: {'✅' if parse_bool(settings.get('daily_report', 1)) else '❌'} {settings.get('daily_time', '07:00')}",
        f"🌙 Kechki hisobot: {'✅' if parse_bool(settings.get('evening_report', 1)) else '❌'} {settings.get('evening_time', '20:00')}",
        "",
        "Quyidagi tugmalar orqali kerakli turdagi bildirishnomalarni yoqing yoki o‘chiring. "
        "Vaqtni o‘zgartirish uchun vaqt tugmasini bosing.",
        "ℹ️ «Bildirishnomalar (umumiy)» o‘chirilsa, barcha avtomatik xabarlar to‘xtaydi.",
    ]
    return "\n".join(lines)


def now_text_for_user() -> str:
    from utils.time_utils import now_utc

    return now_utc().isoformat(timespec="seconds")
