"""Yomg‘ir va qor prognozi handlerlari (alohida bo‘limlar)."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.types import Message

from bot.handlers.common import ensure_location, safe_answer, sync_location_timezone
from bot.handlers.weather import API_DOWN_TEXT
from database.repository import Repository
from services.air_quality_service import AirQualityService
from services.api_client import ApiError
from services.bundle import load_weather_bundle
from services.rain_service import RainService
from services.snow_service import SnowService
from services.weather_service import WeatherService
from utils.constants import BTN_RAIN, BTN_SNOW
from utils.weather_text import format_precip_forecast

logger = logging.getLogger(__name__)
router = Router(name="precip")


async def _precip_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
    event_type: str,
) -> None:
    await state.clear()
    user_id = message.from_user.id
    location = await ensure_location(message, state, repo, user_id)
    if not location:
        return
    user_settings = await repo.get_user_settings(user_id)
    bot_settings = await repo.get_bot_settings()
    units = user_settings.get("units") or "metric"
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
        logger.warning("%s prognozi olinmadi: %s", event_type, exc)
        await safe_answer(message, API_DOWN_TEXT)
        return
    await sync_location_timezone(repo, user_id, location, bundle["forecast"])
    now_local = bundle["now"]
    if event_type == "rain":
        hourly = RainService.hourly_outlook(bundle["forecast"], now=now_local, hours=24)
    else:
        hourly = SnowService.hourly_outlook(bundle["forecast"], now=now_local, hours=24)
    text = format_precip_forecast(
        bundle["forecast"],
        location["city_name"],
        units,
        event_type,
        bundle["events"],
        hourly,
        now=now_local,
    )
    await safe_answer(message, text, disable_web_page_preview=True)


@router.message(F.text == BTN_RAIN)
async def rain_forecast_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await _precip_handler(message, state, repo, weather_service, air_service, "rain")


@router.message(F.text == BTN_SNOW)
async def snow_forecast_handler(
    message: Message,
    state: Any,
    repo: Repository,
    weather_service: WeatherService,
    air_service: AirQualityService,
) -> None:
    await _precip_handler(message, state, repo, weather_service, air_service, "snow")
