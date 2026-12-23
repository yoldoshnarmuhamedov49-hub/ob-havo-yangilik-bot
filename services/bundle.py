"""Ob-havo ma’lumotlarini yagona to‘plamga yig‘ish (prognoz, havo sifati, to‘lqin, hodisalar)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from services.air_quality_service import AirQualityService
from services.forecast_parser import forecast_now
from services.precipitation_service import (
    DEFAULT_HEAVY_RAIN_MM,
    DEFAULT_HEAVY_SNOW_CM,
    build_precipitation_events,
    detect_hazards,
)
from services.weather_service import WeatherService
from utils.helpers import to_float

logger = logging.getLogger(__name__)


def _threshold(settings: dict[str, Any] | None, key: str, default: float) -> float:
    if not settings:
        return default
    value = to_float(settings.get(key))
    return float(value) if value is not None and value > 0 else default


async def load_weather_bundle(
    weather_service: WeatherService,
    air_service: AirQualityService | None,
    latitude: float,
    longitude: float,
    bot_settings: dict[str, Any] | None = None,
    now: datetime | None = None,
    need_air: bool = True,
    need_marine: bool = False,
    forecast_ttl: int = 600,
    air_ttl: int = 900,
) -> dict[str, Any]:
    """Prognoz va (iloji bo‘lsa) havo sifati/to‘lqinlarni parallel yuklaydi.

    Prognoz olinmasa `ApiError` ko‘tariladi. Havo sifati yoki to‘lqinlar
    olinmasa, bundle dagi tegishli maydon `None` bo‘ladi va bu holat
    foydalanuvchiga ochiq ko‘rsatiladi.
    """
    forecast = await weather_service.get_forecast(latitude, longitude, ttl=forecast_ttl)

    air_raw: Any = None
    marine_raw: Any = None
    tasks: list[Any] = []
    if need_air and air_service is not None:
        tasks.append(air_service.get_current(latitude, longitude, ttl=air_ttl))
    else:
        tasks.append(None)
    if need_marine:
        tasks.append(weather_service.get_marine(latitude, longitude))
    else:
        tasks.append(None)

    if tasks[0] is not None or tasks[1] is not None:
        results = await asyncio.gather(
            *(t for t in tasks if t is not None), return_exceptions=True
        )
        result_iter = iter(results)
        if tasks[0] is not None:
            value = next(result_iter)
            if isinstance(value, BaseException):
                logger.warning("Havo sifati olinmadi: %s", type(value).__name__)
            else:
                air_raw = value
        if tasks[1] is not None:
            value = next(result_iter)
            if isinstance(value, BaseException):
                logger.warning("To‘lqin ma’lumotlari olinmadi: %s", type(value).__name__)
            else:
                marine_raw = value

    air_parsed: dict[str, Any] | None = None
    if isinstance(air_raw, dict):
        try:
            air_parsed = AirQualityService.parse(air_raw)
            air_parsed["meta"] = air_raw.get("_meta") or {}
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Havo sifati tahlilida xato: %s", type(exc).__name__)
            air_parsed = None

    now_local = forecast_now(forecast, now)
    heavy_rain = _threshold(bot_settings, "heavy_rain_threshold_mm", DEFAULT_HEAVY_RAIN_MM)
    heavy_snow = _threshold(bot_settings, "heavy_snow_threshold_cm", DEFAULT_HEAVY_SNOW_CM)
    try:
        events = build_precipitation_events(
            forecast,
            now=now_local,
            heavy_rain_mm=heavy_rain,
            heavy_snow_cm=heavy_snow,
            horizon_hours=72,
        )
    except Exception as exc:  # pragma: no cover - himoya
        logger.warning("Yog‘ingarchilik hodisalarini tahlil qilib bo‘lmadi: %s", type(exc).__name__)
        events = []
    try:
        hazards = detect_hazards(forecast, now=now_local, settings=bot_settings or {}, horizon_hours=48)
    except Exception as exc:  # pragma: no cover - himoya
        logger.warning("Xavfli hodisalarni tahlil qilib bo‘lmadi: %s", type(exc).__name__)
        hazards = []

    return {
        "forecast": forecast,
        "air": air_parsed,
        "marine": marine_raw if isinstance(marine_raw, dict) else None,
        "events": events,
        "hazards": hazards,
        "now": now_local,
        "stale": bool((forecast.get("_meta") or {}).get("stale")),
    }
