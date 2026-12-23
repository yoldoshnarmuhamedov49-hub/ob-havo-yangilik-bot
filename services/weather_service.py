"""Open-Meteo ob-havo va dengiz to‘lqinlari xizmati."""
from __future__ import annotations

import logging
from typing import Any

from config import Settings
from services.api_client import ApiClient, ApiError

logger = logging.getLogger(__name__)

CURRENT_FIELDS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,rain,showers,"
    "snowfall,weather_code,cloud_cover,pressure_msl,surface_pressure,wind_speed_10m,"
    "wind_direction_10m,wind_gusts_10m"
)
HOURLY_FIELDS = (
    "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation_probability,precipitation,"
    "rain,showers,snowfall,snow_depth,weather_code,cloud_cover,visibility,wind_speed_10m,"
    "wind_gusts_10m,wind_direction_10m,pressure_msl,freezing_level_height,is_day"
)
DAILY_FIELDS = (
    "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,"
    "sunrise,sunset,daylight_duration,uv_index_max,precipitation_sum,rain_sum,showers_sum,snowfall_sum,"
    "precipitation_hours,precipitation_probability_max,wind_speed_10m_max,wind_gusts_10m_max,"
    "wind_direction_10m_dominant,shortwave_radiation_sum"
)


class WeatherService:
    """Open-Meteo Forecast API (ob-havo) va Marine API (to‘lqinlar) bilan ishlash."""

    def __init__(self, settings: Settings, api: ApiClient) -> None:
        self.settings = settings
        self.api = api

    async def get_forecast(self, latitude: float, longitude: float, ttl: int = 600) -> dict[str, Any]:
        params = {
            "latitude": f"{float(latitude):.3f}",
            "longitude": f"{float(longitude):.3f}",
            "timezone": "auto",
            "forecast_days": 16,
            "current": CURRENT_FIELDS,
            "hourly": HOURLY_FIELDS,
            "daily": DAILY_FIELDS,
        }
        data = await self.api.get_json(
            "weather", self.settings.weather_api_url, params=params, ttl=ttl, stale_ok=False
        )
        if data.get("error") or not isinstance(data.get("hourly"), dict) or not isinstance(data.get("daily"), dict):
            reason = str(data.get("reason") or "Ob-havo API noto‘g‘ri javob qaytardi")
            raise ApiError(reason, "weather", 400)
        if not isinstance(data.get("current"), dict):
            raise ApiError("Joriy ob-havo ma’lumotlari API javobida yo‘q", "weather")
        return data

    async def get_marine(self, latitude: float, longitude: float, ttl: int = 1800) -> dict[str, Any] | None:
        """Dengiz bo‘yidagi joylar uchun to‘lqin ma’lumotlari. Quruqlikda qiymatlar null bo‘ladi."""
        params = {
            "latitude": f"{float(latitude):.3f}",
            "longitude": f"{float(longitude):.3f}",
            "timezone": "auto",
            "current": "wave_height,wave_direction,wave_period,wind_wave_height,swell_wave_height",
        }
        try:
            data = await self.api.get_json(
                "marine", self.settings.marine_api_url, params=params, ttl=ttl, stale_ok=False
            )
        except ApiError as exc:
            logger.info("To‘lqin ma’lumoti olinmadi (%s): %s", f"{latitude:.2f},{longitude:.2f}", exc)
            return None
        if data.get("error"):
            return None
        return data
