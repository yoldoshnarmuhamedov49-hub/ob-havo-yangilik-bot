"""Open-Meteo Air Quality API xizmati."""
from __future__ import annotations

from typing import Any

from config import Settings
from services.api_client import ApiClient, ApiError
from utils.helpers import to_float, to_int
from utils.time_utils import get_zone, parse_local

CURRENT_FIELDS = (
    "pm2_5,pm10,ozone,nitrogen_dioxide,carbon_monoxide,us_aqi,us_aqi_pm2_5,us_aqi_pm10,"
    "us_aqi_ozone,us_aqi_nitrogen_dioxide,us_aqi_carbon_monoxide"
)


class AirQualityService:
    def __init__(self, settings: Settings, api: ApiClient) -> None:
        self.settings = settings
        self.api = api

    async def get_current(self, latitude: float, longitude: float, ttl: int = 900) -> dict[str, Any]:
        params = {
            "latitude": f"{float(latitude):.3f}",
            "longitude": f"{float(longitude):.3f}",
            "timezone": "auto",
            "forecast_days": 2,
            "current": CURRENT_FIELDS,
        }
        data = await self.api.get_json(
            "air_quality", self.settings.air_quality_api_url, params=params, ttl=ttl, stale_ok=False
        )
        if data.get("error") or not isinstance(data.get("current"), dict):
            raise ApiError("Havo sifati API noto‘g‘ri javob qaytardi", "air_quality")
        return data

    @staticmethod
    def parse(data: dict[str, Any]) -> dict[str, Any]:
        cur = data.get("current") or {}
        tz_name = str(data.get("timezone") or "Asia/Tashkent")
        time_value = cur.get("time")
        observed = parse_local(str(time_value), tz_name) if time_value else None
        return {
            "time": observed,
            "timezone": tz_name,
            "aqi": to_int(cur.get("us_aqi")),
            "pm2_5": to_float(cur.get("pm2_5")),
            "pm10": to_float(cur.get("pm10")),
            "ozone": to_float(cur.get("ozone")),
            "nitrogen_dioxide": to_float(cur.get("nitrogen_dioxide")),
            "carbon_monoxide": to_float(cur.get("carbon_monoxide")),
            "aqi_pm2_5": to_int(cur.get("us_aqi_pm2_5")),
            "aqi_pm10": to_int(cur.get("us_aqi_pm10")),
            "aqi_ozone": to_int(cur.get("us_aqi_ozone")),
            "aqi_no2": to_int(cur.get("us_aqi_nitrogen_dioxide")),
            "aqi_co": to_int(cur.get("us_aqi_carbon_monoxide")),
            "units": data.get("current_units") or {},
            "meta": data.get("_meta") or {},
            "raw_available": bool(cur),
        }
