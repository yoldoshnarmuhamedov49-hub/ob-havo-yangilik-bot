"""Ob-havo (Open-Meteo + MET Norway jonli zaxira) va dengiz to‘lqinlari xizmati."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from config import Settings
from services.api_client import ApiClient, ApiError
from utils.helpers import to_float
from utils.time_utils import get_zone, iso_utc

logger = logging.getLogger(__name__)

MET_NO_FORECAST_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
MET_NO_SUNRISE_URL = "https://api.met.no/weatherapi/sunrise/3.0/sun"
OPEN_METEO_COOLDOWN_SECONDS = 300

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

# MET Norway symbol_code (vaqt qo‘shimchasisiz) -> (WMO kodi, tur: clear|fog|rain|showers|snow|mixed|thunder)
_MET_NO_SYMBOL_MAP: dict[str, tuple[int, str]] = {
    "clearsky": (0, "clear"),
    "fair": (1, "clear"),
    "partlycloudy": (2, "clear"),
    "cloudy": (3, "clear"),
    "fog": (45, "fog"),
    "lightrain": (61, "rain"),
    "rain": (63, "rain"),
    "heavyrain": (65, "rain"),
    "lightrainshowers": (80, "showers"),
    "rainshowers": (81, "showers"),
    "heavyrainshowers": (82, "showers"),
    "lightsnow": (71, "snow"),
    "snow": (73, "snow"),
    "heavysnow": (75, "snow"),
    "lightsnowshowers": (85, "snow"),
    "snowshowers": (85, "snow"),
    "heavysnowshowers": (86, "snow"),
    "lightsleet": (63, "mixed"),
    "sleet": (63, "mixed"),
    "heavysleet": (65, "mixed"),
    "lightsleetshowers": (81, "mixed"),
    "sleetshowers": (81, "mixed"),
    "heavysleetshowers": (82, "mixed"),
}


def map_met_symbol(symbol_code: str | None) -> tuple[int, str, int | None]:
    """MET Norway symbol_code ni (wmo_code, precip_kind, is_day_or_none) ga o‘giradi."""
    raw = str(symbol_code or "").strip().lower()
    if not raw:
        return 3, "clear", None
    is_day: int | None = None
    for suffix, flag in (("_day", 1), ("_night", 0), ("_polartwilight", 0)):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)]
            is_day = flag
            break
    if "thunder" in raw:
        if "sleet" in raw:
            return 95, "mixed", is_day
        if "snow" in raw:
            return 95, "snow", is_day
        return 95, "thunder", is_day
    if raw in _MET_NO_SYMBOL_MAP:
        wmo, kind = _MET_NO_SYMBOL_MAP[raw]
        return wmo, kind, is_day
    if "sleet" in raw:
        return 63, "mixed", is_day
    if "snow" in raw:
        return (75 if "heavy" in raw else 73), "snow", is_day
    if "rain" in raw:
        if "shower" in raw:
            return (82 if "heavy" in raw else 81), "showers", is_day
        return (65 if "heavy" in raw else 63), "rain", is_day
    if "fog" in raw:
        return 45, "fog", is_day
    return 3, "clear", is_day


def _split_precip_amount(amount: float, kind: str) -> tuple[float, float, float]:
    """(rain_mm, showers_mm, snowfall_cm) ga ajratadi (haroratdan taxmin qilinmaydi)."""
    amt = max(0.0, float(amount or 0.0))
    if kind == "snow":
        return 0.0, 0.0, round(amt, 2)
    if kind == "mixed":
        half = round(amt / 2.0, 2)
        return half, 0.0, half
    if kind == "showers":
        return 0.0, round(amt, 2), 0.0
    if kind in ("rain", "thunder"):
        return round(amt, 2), 0.0, 0.0
    return 0.0, 0.0, 0.0


def _parse_utc_iso(value: str) -> datetime:
    text = str(value).replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _format_offset(dt: datetime) -> str:
    offset = dt.utcoffset() or timedelta(0)
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    total_minutes = abs(total_minutes)
    return f"{sign}{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _convert_met_no_to_open_meteo(
    raw: dict[str, Any],
    tz_name: str,
    sun_by_date: dict[str, tuple[str | None, str | None]] | None = None,
) -> dict[str, Any]:
    """MET Norway Locationforecast 2.0 javobini Open-Meteo sxemasiga o‘giradi."""
    props = raw.get("properties") or {}
    timeseries = props.get("timeseries") or []
    if not isinstance(timeseries, list) or not timeseries:
        raise ApiError("MET Norway bo‘sh prognoz qaytardi", "met_no")

    tz = get_zone(tz_name)
    sun_map = sun_by_date or {}

    hourly_time: list[str] = []
    hourly_temp: list[float | None] = []
    hourly_feels: list[float | None] = []
    hourly_hum: list[float | None] = []
    hourly_prob: list[int] = []
    hourly_precip: list[float] = []
    hourly_rain: list[float] = []
    hourly_showers: list[float] = []
    hourly_snow: list[float] = []
    hourly_snow_depth: list[float | None] = []
    hourly_code: list[int] = []
    hourly_cloud: list[float | None] = []
    hourly_vis: list[float | None] = []
    hourly_wind: list[float | None] = []
    hourly_gusts: list[float | None] = []
    hourly_wdir: list[float | None] = []
    hourly_press: list[float | None] = []
    hourly_freeze: list[float | None] = []
    hourly_is_day: list[int] = []

    daily_buckets: dict[str, dict[str, Any]] = {}
    parsed_points: list[dict[str, Any]] = []

    for item in timeseries:
        time_raw = item.get("time")
        data = item.get("data") or {}
        instant = (data.get("instant") or {}).get("details") or {}
        if not time_raw or not instant:
            continue
        local_dt = _parse_utc_iso(str(time_raw)).astimezone(tz)
        local_str = local_dt.strftime("%Y-%m-%dT%H:%M")
        date_str = local_dt.date().isoformat()

        block = data.get("next_1_hours") or data.get("next_6_hours") or data.get("next_12_hours") or {}
        symbol = (block.get("summary") or {}).get("symbol_code")
        details = block.get("details") or {}
        wmo, kind, sym_is_day = map_met_symbol(symbol)
        is_day = sym_is_day if sym_is_day is not None else (1 if 7 <= local_dt.hour < 18 else 0)

        precip_total = to_float(details.get("precipitation_amount"), 0.0) or 0.0
        rain_mm, showers_mm, snow_cm = _split_precip_amount(precip_total, kind)
        raw_prob = details.get("probability_of_precipitation")
        if raw_prob is None:
            prob = 0
        else:
            prob = int(round(float(raw_prob)))

        temp = to_float(instant.get("air_temperature"))
        feels = to_float(instant.get("apparent_air_temperature"))
        hum = to_float(instant.get("relative_humidity"))
        cloud = to_float(instant.get("cloud_area_fraction"))
        press = to_float(instant.get("air_pressure_at_sea_level"))
        wind_ms = to_float(instant.get("wind_speed"))
        wind_kmh = round(wind_ms * 3.6, 1) if wind_ms is not None else None
        gust_ms = to_float(instant.get("wind_speed_of_gust"))
        gust_kmh = round(gust_ms * 3.6, 1) if gust_ms is not None else None
        wdir = to_float(instant.get("wind_from_direction"))
        uv = to_float(instant.get("ultraviolet_index_clear_sky"))

        hourly_time.append(local_str)
        hourly_temp.append(temp)
        hourly_feels.append(feels if feels is not None else temp)
        hourly_hum.append(hum)
        hourly_prob.append(prob)
        hourly_precip.append(round(precip_total, 2))
        hourly_rain.append(rain_mm)
        hourly_showers.append(showers_mm)
        hourly_snow.append(snow_cm)
        hourly_snow_depth.append(None)
        hourly_code.append(wmo)
        hourly_cloud.append(cloud)
        hourly_vis.append(None)
        hourly_wind.append(wind_kmh)
        hourly_gusts.append(gust_kmh)
        hourly_wdir.append(wdir)
        hourly_press.append(press)
        hourly_freeze.append(None)
        hourly_is_day.append(is_day)

        parsed_points.append({
            "time": local_str,
            "temp": temp,
            "feels": feels if feels is not None else temp,
            "hum": hum,
            "is_day": is_day,
            "precip": round(precip_total, 2),
            "rain": rain_mm,
            "showers": showers_mm,
            "snow": snow_cm,
            "wmo": wmo,
            "cloud": cloud,
            "press": press,
            "wind": wind_kmh,
            "gust": gust_kmh,
            "wdir": wdir,
        })

        bucket = daily_buckets.setdefault(date_str, {
            "temps": [], "feels": [], "codes": [], "precip": 0.0, "rain": 0.0,
            "showers": 0.0, "snow": 0.0, "prob": 0, "winds": [], "gusts": [],
            "wdirs": [], "uvs": [],
        })
        if temp is not None:
            bucket["temps"].append(temp)
        if feels is not None:
            bucket["feels"].append(feels)
        elif temp is not None:
            bucket["feels"].append(temp)
        bucket["codes"].append(wmo)
        bucket["precip"] += precip_total
        bucket["rain"] += rain_mm
        bucket["showers"] += showers_mm
        bucket["snow"] += snow_cm
        if prob > bucket["prob"]:
            bucket["prob"] = prob
        if wind_kmh is not None:
            bucket["winds"].append(wind_kmh)
        if gust_kmh is not None:
            bucket["gusts"].append(gust_kmh)
        if wdir is not None:
            bucket["wdirs"].append(wdir)
        if uv is not None:
            bucket["uvs"].append(uv)

    if not parsed_points:
        raise ApiError("MET Norway foydali ob-havo nuqtalarini qaytarmadi", "met_no")

    first = parsed_points[0]
    current = {
        "time": first["time"],
        "temperature_2m": first["temp"],
        "relative_humidity_2m": first["hum"],
        "apparent_temperature": first["feels"],
        "is_day": first["is_day"],
        "precipitation": first["precip"],
        "rain": first["rain"],
        "showers": first["showers"],
        "snowfall": first["snow"],
        "weather_code": first["wmo"],
        "cloud_cover": first["cloud"],
        "pressure_msl": first["press"],
        "surface_pressure": first["press"],
        "wind_speed_10m": first["wind"],
        "wind_direction_10m": first["wdir"],
        "wind_gusts_10m": first["gust"],
    }

    daily_dates = sorted(daily_buckets.keys())
    daily: dict[str, list[Any]] = {
        "time": [],
        "weather_code": [],
        "temperature_2m_max": [],
        "temperature_2m_min": [],
        "apparent_temperature_max": [],
        "apparent_temperature_min": [],
        "sunrise": [],
        "sunset": [],
        "daylight_duration": [],
        "uv_index_max": [],
        "precipitation_sum": [],
        "rain_sum": [],
        "showers_sum": [],
        "snowfall_sum": [],
        "precipitation_hours": [],
        "precipitation_probability_max": [],
        "wind_speed_10m_max": [],
        "wind_gusts_10m_max": [],
        "wind_direction_10m_dominant": [],
        "shortwave_radiation_sum": [],
    }
    for d in daily_dates:
        b = daily_buckets[d]
        dominant_code = Counter(b["codes"]).most_common(1)[0][0] if b["codes"] else 3
        sr, ss = sun_map.get(d, (None, None))
        daily["time"].append(d)
        daily["weather_code"].append(dominant_code)
        daily["temperature_2m_max"].append(max(b["temps"]) if b["temps"] else None)
        daily["temperature_2m_min"].append(min(b["temps"]) if b["temps"] else None)
        daily["apparent_temperature_max"].append(max(b["feels"]) if b["feels"] else None)
        daily["apparent_temperature_min"].append(min(b["feels"]) if b["feels"] else None)
        daily["sunrise"].append(sr)
        daily["sunset"].append(ss)
        daily["daylight_duration"].append(None)
        daily["uv_index_max"].append(max(b["uvs"]) if b["uvs"] else None)
        daily["precipitation_sum"].append(round(b["precip"], 2))
        daily["rain_sum"].append(round(b["rain"], 2))
        daily["showers_sum"].append(round(b["showers"], 2))
        daily["snowfall_sum"].append(round(b["snow"], 2))
        daily["precipitation_hours"].append(0.0)
        daily["precipitation_probability_max"].append(b["prob"])
        daily["wind_speed_10m_max"].append(max(b["winds"]) if b["winds"] else None)
        daily["wind_gusts_10m_max"].append(max(b["gusts"]) if b["gusts"] else None)
        daily["wind_direction_10m_dominant"].append(b["wdirs"][0] if b["wdirs"] else None)
        daily["shortwave_radiation_sum"].append(None)

    meta = dict(raw.get("_meta") or {})
    meta["provider"] = "MET Norway"
    meta["stale"] = False
    meta.setdefault("fetched_at", iso_utc())
    return {
        "timezone": tz_name,
        "current": current,
        "hourly": {
            "time": hourly_time,
            "temperature_2m": hourly_temp,
            "apparent_temperature": hourly_feels,
            "relative_humidity_2m": hourly_hum,
            "precipitation_probability": hourly_prob,
            "precipitation": hourly_precip,
            "rain": hourly_rain,
            "showers": hourly_showers,
            "snowfall": hourly_snow,
            "snow_depth": hourly_snow_depth,
            "weather_code": hourly_code,
            "cloud_cover": hourly_cloud,
            "visibility": hourly_vis,
            "wind_speed_10m": hourly_wind,
            "wind_gusts_10m": hourly_gusts,
            "wind_direction_10m": hourly_wdir,
            "pressure_msl": hourly_press,
            "freezing_level_height": hourly_freeze,
            "is_day": hourly_is_day,
        },
        "daily": daily,
        "_meta": meta,
    }


class WeatherService:
    """Open-Meteo (asosiy), MET Norway (jonli zaxira) va Marine API bilan ishlash."""

    def __init__(self, settings: Settings, api: ApiClient) -> None:
        self.settings = settings
        self.api = api
        self._open_meteo_cooldown_until: float = 0.0

    async def _fetch_open_meteo(self, latitude: float, longitude: float, ttl: int) -> dict[str, Any]:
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
            "weather",
            self.settings.weather_api_url,
            params=params,
            ttl=ttl,
            stale_ok=False,
            retries=1,
            retry_on_429=False,
        )
        if data.get("error") or not isinstance(data.get("hourly"), dict) or not isinstance(data.get("daily"), dict):
            reason = str(data.get("reason") or "Ob-havo API noto‘g‘ri javob qaytardi")
            raise ApiError(reason, "weather", 400)
        if not isinstance(data.get("current"), dict):
            raise ApiError("Joriy ob-havo ma’lumotlari API javobida yo‘q", "weather")
        meta = dict(data.get("_meta") or {})
        meta.setdefault("provider", "Open-Meteo")
        data["_meta"] = meta
        return data

    async def _fetch_met_no_sunrise(
        self, latitude: float, longitude: float, date_str: str, offset_str: str
    ) -> tuple[str | None, str | None]:
        params = {
            "lat": f"{float(latitude):.3f}",
            "lon": f"{float(longitude):.3f}",
            "date": date_str,
            "offset": offset_str,
        }
        try:
            data = await self.api.get_json(
                "met_no_sun",
                MET_NO_SUNRISE_URL,
                params=params,
                ttl=21600,
                stale_ok=False,
                retries=0,
                retry_on_429=False,
            )
        except ApiError:
            return None, None
        props = data.get("properties") or {}
        sr = ((props.get("sunrise") or {}).get("time"))
        ss = ((props.get("sunset") or {}).get("time"))
        sr_clean = str(sr)[:16] if sr else None
        ss_clean = str(ss)[:16] if ss else None
        return sr_clean, ss_clean

    async def _fetch_met_no(
        self, latitude: float, longitude: float, ttl: int, timezone_name: str | None = None
    ) -> dict[str, Any]:
        tz_name = timezone_name or self.settings.default_timezone or "Asia/Tashkent"
        params = {
            "lat": f"{float(latitude):.3f}",
            "lon": f"{float(longitude):.3f}",
        }
        raw = await self.api.get_json(
            "met_no",
            MET_NO_FORECAST_URL,
            params=params,
            ttl=ttl,
            stale_ok=False,
            retries=1,
            retry_on_429=False,
        )
        now_local = datetime.now(get_zone(tz_name))
        offset_str = _format_offset(now_local)
        today_str = now_local.date().isoformat()
        tomorrow_str = (now_local.date() + timedelta(days=1)).isoformat()
        sr_today, sr_tomorrow = await asyncio.gather(
            self._fetch_met_no_sunrise(latitude, longitude, today_str, offset_str),
            self._fetch_met_no_sunrise(latitude, longitude, tomorrow_str, offset_str),
        )
        sun_map = {today_str: sr_today, tomorrow_str: sr_tomorrow}
        return _convert_met_no_to_open_meteo(raw, tz_name, sun_by_date=sun_map)

    async def get_forecast(
        self,
        latitude: float,
        longitude: float,
        ttl: int = 600,
        timezone_name: str | None = None,
    ) -> dict[str, Any]:
        if time.monotonic() >= self._open_meteo_cooldown_until:
            try:
                return await self._fetch_open_meteo(latitude, longitude, ttl=ttl)
            except ApiError as exc:
                if exc.status == 429:
                    self._open_meteo_cooldown_until = time.monotonic() + OPEN_METEO_COOLDOWN_SECONDS
                    logger.warning(
                        "Open-Meteo HTTP 429: %s soniya tanaffus, MET Norway jonli zaxira API ga o‘tilmoqda",
                        OPEN_METEO_COOLDOWN_SECONDS,
                    )
                else:
                    logger.warning("Open-Meteo xatosi (%s), MET Norway jonli zaxira API sinab ko‘rilmoqda", exc)
        return await self._fetch_met_no(latitude, longitude, ttl=ttl, timezone_name=timezone_name)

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
                "marine", self.settings.marine_api_url, params=params, ttl=ttl, stale_ok=False, retries=0, retry_on_429=False
            )
        except ApiError as exc:
            logger.info("To‘lqin ma’lumoti olinmadi (%s): %s", f"{latitude:.2f},{longitude:.2f}", exc)
            return None
        if data.get("error"):
            return None
        return data
