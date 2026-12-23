"""Ob-havo bo‘limlari: hozirgi, bugungi, haftalik, 14 kunlik, quyosh, havo sifati, ogohlantirishlar."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import ensure_location, safe_answer, safe_edit, sync_location_timezone
from bot.keyboards.inline import forecast_days_keyboard
from database.repository import Repository
from services.air_quality_service import AirQualityService
from services.api_client import ApiError
from services.bundle import load_weather_bundle
from services.weather_service import WeatherService
from utils.constants import (
    BTN_AIR,
    BTN_ALERTS,
    BTN_DAYS14,
    BTN_SUN,
    BTN_TODAY,
    BTN_WEATHER_NOW,
    BTN_WEEKLY,
)
from utils.helpers import esc
from utils.weather_text import (
    format_air_quality,
    format_alerts_overview,
    format_current_weather,
    format_forecast,
    format_sun_times,
    format_today_weather,
)

logger = logging.getLogger(__name__)
router = Router(name="weather")

API_DOWN_TEXT = (
    "⚠️ Ob-havo ma’lumotlarini hozircha olib bo‘lmadi (API vaqtincha javob bermadi).\n"
    "Iltimos, biroz keyin qayta urinib ko‘ring."
)


async def _prepare(message: Message, state: Any, repo: Repository) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    user_id = message.from_user.id
    location = await ensure_location(message, state, repo, user_id)
    if not location:
        return None
    user_settings = await repo.get_user_settings(user_id)
    bot_settings = await repo.get_bot_settings()
    return location, user_settings, bot_settings


@router.message(F.text == BTN_WEATHER_NOW)
async def weather_now_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, user_settings, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=True,
            need_marine=True,
        )
    except ApiError as exc:
        logger.warning("Hozirgi ob-havo olinmadi: %s (service=%s, status=%s)", exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, message.from_user.id, location, bundle["forecast"])
    text = format_current_weather(
        bundle["forecast"],
        location["city_name"],
        user_settings.get("units") or "metric",
        marine=bundle.get("marine"),
        air=bundle.get("air"),
        now=bundle["now"],
    )
    await safe_answer(message, text, disable_web_page_preview=True)


@router.message(F.text == BTN_TODAY)
async def today_weather_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, user_settings, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=True,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Bugungi ob-havo olinmadi: %s (service=%s, status=%s)", exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, message.from_user.id, location, bundle["forecast"])
    text = format_today_weather(
        bundle["forecast"],
        location["city_name"],
        user_settings.get("units") or "metric",
        air=bundle.get("air"),
        now=bundle["now"],
    )
    await safe_answer(message, text, disable_web_page_preview=True)


async def _forecast_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
    days: int,
) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, user_settings, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=False,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Prognoz olinmadi (%s kun): %s (service=%s, status=%s)", days, exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, message.from_user.id, location, bundle["forecast"])
    text = format_forecast(
        bundle["forecast"],
        location["city_name"],
        user_settings.get("units") or "metric",
        days=days,
        now=bundle["now"],
    )
    await safe_answer(
        message,
        text,
        reply_markup=forecast_days_keyboard(days),
        disable_web_page_preview=True,
    )


@router.message(F.text == BTN_WEEKLY)
async def weekly_forecast_handler(message: Message, state: Any, repo: Repository, weather_service: WeatherService, air_service: AirQualityService) -> None:
    await _forecast_handler(message, state, repo, weather_service, air_service, 7)


@router.message(F.text == BTN_DAYS14)
async def days14_forecast_handler(message: Message, state: Any, repo: Repository, weather_service: WeatherService, air_service: AirQualityService) -> None:
    await _forecast_handler(message, state, repo, weather_service, air_service, 14)


@router.callback_query(F.data.startswith("fc:days:"))
async def forecast_days_callback(
    callback: CallbackQuery,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    raw = (callback.data or "").split(":", 2)[2] if callback.data else ""
    try:
        days = int(raw)
    except ValueError:
        await callback.answer("Noto‘g‘ri muddat.", show_alert=True)
        return
    if days not in (3, 7, 14):
        await callback.answer("Noto‘g‘ri muddat.", show_alert=True)
        return
    user_id = callback.from_user.id
    location = await repo.get_user_location(user_id)
    if not location:
        await callback.answer("Avval shahringizni tanlang.", show_alert=True)
        return
    user_settings = await repo.get_user_settings(user_id)
    bot_settings = await repo.get_bot_settings()
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=False,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Prognoz olinmadi (%s kun, cb): %s (service=%s, status=%s)", days, exc, exc.service, exc.status)
        await callback.answer("Ob-havo API vaqtincha javob bermadi.", show_alert=True)
        return
    await sync_location_timezone(repo, user_id, location, bundle["forecast"])
    text = format_forecast(
        bundle["forecast"],
        location["city_name"],
        user_settings.get("units") or "metric",
        days=days,
        now=bundle["now"],
    )
    await callback.answer(f"{days} kunlik prognoz")
    await safe_edit(callback, text, reply_markup=forecast_days_keyboard(days))


@router.message(F.text == BTN_SUN)
async def sun_times_handler(message: Message, state: Any, repo: Repository, weather_service: WeatherService, air_service: AirQualityService) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, _, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=False,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Quyosh vaqtlari olinmadi: %s (service=%s, status=%s)", exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, message.from_user.id, location, bundle["forecast"])
    text = format_sun_times(bundle["forecast"], location["city_name"], now=bundle["now"])
    await safe_answer(message, text, disable_web_page_preview=True)


@router.message(F.text == BTN_AIR)
async def air_quality_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, user_settings, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=True,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Havo sifati uchun prognoz olinmadi: %s (service=%s, status=%s)", exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    parsed_air = bundle.get("air")
    if not parsed_air:
        await safe_answer(
            message,
            f"🌬 <b>HAVO SIFATI — {esc(location['city_name'])}</b>\n\n"
            "Havo sifati ma’lumotlarini hozircha olib bo‘lmadi (API xatosi yoki bu hudud uchun ma’lumot yo‘q). "
            "Iltimos, birozdan so‘ng qayta urinib ko‘ring.",
        )
        return
    text = format_air_quality(parsed_air, location["city_name"], user_settings.get("units") or "metric")
    await safe_answer(message, text, disable_web_page_preview=True)


@router.message(F.text == BTN_ALERTS)
async def alerts_overview_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await state.clear()
    prepared = await _prepare(message, state, repo)
    if not prepared:
        return
    location, user_settings, bot_settings = prepared
    try:
        bundle = await load_weather_bundle(
            weather_service,
            air_service,
            float(location["latitude"]),
            float(location["longitude"]),
            bot_settings,
            need_air=False,
            need_marine=False,
        )
    except ApiError as exc:
        logger.warning("Ogohlantirishlar uchun prognoz olinmadi: %s (service=%s, status=%s)", exc, exc.service, exc.status)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, message.from_user.id, location, bundle["forecast"])
    text = format_alerts_overview(
        bundle["forecast"],
        location["city_name"],
        user_settings.get("units") or "metric",
        bundle["events"],
        bundle["hazards"],
        now=bundle["now"],
    )
    await safe_answer(message, text, disable_web_page_preview=True)
