"""Shaharni tanlash: ro‘yxatdan, qidiruv orqali va Telegram joylashuvi bilan."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import prompt_city_selection, safe_answer, sync_location_timezone
from bot.keyboards.inline import city_search_keyboard
from bot.keyboards.main_menu import main_menu_keyboard
from bot.states import CityStates
from database.repository import Repository
from services.api_client import ApiError
from services.geocoding_service import GeocodingService
from utils.constants import ALL_MENU_TEXTS, BTN_BACK, BTN_CITY, UZBEK_CITIES
from utils.helpers import esc, normalize_city_query

logger = logging.getLogger(__name__)
router = Router(name="city")


def _city_confirmation(city_name: str, country: str | None, admin1: str | None, lat: float, lon: float) -> str:
    lines = [
        "✅ <b>Shahar tanlandi!</b>",
        f"📍 Shahar: <b>{esc(city_name)}</b>",
    ]
    details = ", ".join(part for part in (str(country or "").strip(), str(admin1 or "").strip()) if part)
    if details:
        lines.append(f"🌍 Hudud: {esc(details)}")
    lines.append(f"🧭 Koordinatalar: {lat:.3f}, {lon:.3f}")
    lines.append("")
    lines.append("Endi menyudan kerakli bo‘limni tanlashingiz mumkin. 🤖")
    return "\n".join(lines)


async def _save_location(
    message: Message,
    state: Any,
    repo: Repository,
    user_id: int,
    city_name: str,
    latitude: float,
    longitude: float,
    country: str | None = None,
    admin1: str | None = None,
    timezone_name: str | None = None,
) -> None:
    tz_value = timezone_name if timezone_name and timezone_name != "auto" else "Asia/Tashkent"
    await repo.ensure_user_settings(user_id)
    await repo.set_user_location(
        user_id=user_id,
        city_name=city_name,
        latitude=latitude,
        longitude=longitude,
        country=country or None,
        admin1=admin1 or None,
        timezone_name=tz_value,
    )
    await state.clear()
    is_admin = await repo.is_admin(user_id)
    await safe_answer(
        message,
        _city_confirmation(city_name, country, admin1, latitude, longitude),
        reply_markup=main_menu_keyboard(is_admin),
        disable_web_page_preview=True,
    )


async def _search_city_and_show(
    message: Message, state: Any, geocoding: GeocodingService, query: str
) -> None:
    cleaned = normalize_city_query(query)
    if len(cleaned) < 2:
        await safe_answer(message, "🔍 Shahar nomini kamida 2 ta harf bilan yozing (masalan: «Samarqand»).")
        return
    await state.set_state(CityStates.waiting_city)
    try:
        results = await geocoding.search(cleaned, count=8)
    except ApiError as exc:
        logger.warning("Shahar qidiruvida API xatosi: %s", exc)
        await safe_answer(
            message,
            "⚠️ Shahar qidiruv xizmatiga hozircha ulanib bo‘lmadi. Iltimos, birozdan so‘ng qayta urinib ko‘ring "
            "yoki ro‘yxatdagi O‘zbekiston shaharlaridan birini tanlang.",
        )
        return
    if not results:
        await safe_answer(
            message,
            f"❌ «{esc(cleaned)}» bo‘yicha shahar topilmadi.\n"
            "Boshqa nom bilan urinib ko‘ring (masalan, inglizcha yoki ruscha yozib) yoki ro‘yxatdan tanlang.",
        )
        return
    await state.update_data(results=results)
    await safe_answer(
        message,
        f"🔍 <b>«{esc(cleaned)}» bo‘yicha topilgan shaharlar:</b>\nKerakli shaharni tanlang:",
        reply_markup=city_search_keyboard(results),
        disable_web_page_preview=True,
    )


async def _handle_location(message: Message, state: Any, repo: Repository, geocoding: GeocodingService) -> None:
    """Telegramdan statik yoki jonli joylashuvni oladi va bazadagi joyni yangilaydi."""
    user_id = message.from_user.id
    latitude = float(message.location.latitude)
    longitude = float(message.location.longitude)
    place = await geocoding.reverse(latitude, longitude)
    await _save_location(
        message,
        state,
        repo,
        user_id,
        city_name=str(place.get("name") or "Tanlangan joylashuv"),
        latitude=latitude,
        longitude=longitude,
        country=place.get("country"),
        admin1=place.get("admin1"),
        timezone_name=place.get("timezone"),
    )


# ---------------------------------------------------------------------------
# Kirish nuqtasi
# ---------------------------------------------------------------------------
@router.message(F.text == BTN_CITY)
async def city_button_handler(message: Message, state: Any) -> None:
    await prompt_city_selection(message, state)


# ---------------------------------------------------------------------------
# Inline tanlovlar
# ---------------------------------------------------------------------------
@router.callback_query(F.data.startswith("city:set:"))
async def city_pick_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    raw_idx = callback.data.split(":", 2)[2] if callback.data else ""
    try:
        idx = int(raw_idx)
        city = UZBEK_CITIES[idx]
    except (ValueError, IndexError):
        await callback.answer("Shahar topilmadi.", show_alert=True)
        return
    await callback.answer(f"📍 {city['name']} tanlandi")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _save_location(
        callback.message,
        state,
        repo,
        callback.from_user.id,
        city_name=city["name"],
        latitude=float(city["lat"]),
        longitude=float(city["lon"]),
        country=city.get("country"),
        admin1=city.get("admin1"),
        timezone_name="Asia/Tashkent",
    )


@router.callback_query(F.data == "city:search")
async def city_search_callback(callback: CallbackQuery, state: Any) -> None:
    await state.set_state(CityStates.waiting_city)
    await callback.answer()
    await safe_answer(
        callback.message,
        "🔍 Shahar nomini yozing (masalan: «Samarqand», «Buxoro» yoki «Istanbul»).",
    )


@router.callback_query(F.data.startswith("city:geo:"))
async def city_geo_pick_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    data = await state.get_data()
    results = data.get("results") or []
    raw_idx = callback.data.split(":", 2)[2] if callback.data else ""
    try:
        idx = int(raw_idx)
        city = results[idx]
    except (ValueError, IndexError, TypeError):
        await callback.answer("Natija eskirgan. Iltimos, shahar nomini qaytadan yozing.", show_alert=True)
        return
    await callback.answer(f"📍 {city.get('name')} tanlandi")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _save_location(
        callback.message,
        state,
        repo,
        callback.from_user.id,
        city_name=str(city.get("name") or "Shahar"),
        latitude=float(city["latitude"]),
        longitude=float(city["longitude"]),
        country=city.get("country"),
        admin1=city.get("admin1"),
        timezone_name=city.get("timezone"),
    )


# ---------------------------------------------------------------------------
# Joylashuv va matnli qidiruv
# ---------------------------------------------------------------------------
@router.edited_message(F.location)
async def live_location_update_handler(message: Message, state: Any, repo: Repository, geocoding_service: GeocodingService) -> None:
    """Telegram jonli joylashuvni yangilaganda bazadagi shaharni ham yangilaydi."""
    await _handle_location(message, state, repo, geocoding_service)


@router.message(CityStates.waiting_city, F.location)
async def location_in_state_handler(message: Message, state: Any, repo: Repository, geocoding_service: GeocodingService) -> None:
    await _handle_location(message, state, repo, geocoding_service)


@router.message(F.location)
async def location_any_handler(message: Message, state: Any, repo: Repository, geocoding_service: GeocodingService) -> None:
    await state.set_state(CityStates.waiting_city)
    await _handle_location(message, state, repo, geocoding_service)


@router.message(CityStates.waiting_city, F.text == BTN_BACK)
async def city_back_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    is_admin = await repo.is_admin(message.from_user.id)
    await safe_answer(message, "🏠 Asosiy menyu", reply_markup=main_menu_keyboard(is_admin))


@router.message(CityStates.waiting_city, F.text, ~F.text.in_(ALL_MENU_TEXTS), ~F.text.startswith("/"))
async def city_text_search_in_state(message: Message, state: Any, geocoding_service: GeocodingService) -> None:
    await _search_city_and_show(message, state, geocoding_service, message.text or "")


@router.message(StateFilter(None), F.text, ~F.text.in_(ALL_MENU_TEXTS), ~F.text.startswith("/"))
async def city_text_search_any(message: Message, state: Any, geocoding_service: GeocodingService) -> None:
    """Asosiy menyudan tashqari har qanday matn shahar qidiruvi sifatida qabul qilinadi."""
    await _search_city_and_show(message, state, geocoding_service, message.text or "")
