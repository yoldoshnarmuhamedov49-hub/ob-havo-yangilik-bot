"""Open-Meteo javoblarini qulay ko‘rinishga keltiruvchi yordamchi funksiyalar."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from utils.helpers import to_float, to_int
from utils.time_utils import get_zone, parse_local


def forecast_tz(data: dict[str, Any]) -> str:
    return str(data.get("timezone") or "Asia/Tashkent")


def forecast_now(data: dict[str, Any], reference: datetime | None = None) -> datetime:
    """Prognoz vaqt mintaqasidagi hozirgi vaqt."""
    if reference is not None:
        tz = get_zone(forecast_tz(data))
        return reference.astimezone(tz) if reference.tzinfo else reference.replace(tzinfo=tz)
    return datetime.now(get_zone(forecast_tz(data)))


def parse_forecast_time(value: Any, tz_name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=get_zone(tz_name))
    return parse_local(str(value), tz_name)


def _series(data: dict[str, Any], block: str) -> dict[str, list[Any]]:
    value = data.get(block)
    return value if isinstance(value, dict) else {}


def _at(series: dict[str, list[Any]], key: str, index: int) -> Any:
    values = series.get(key)
    if isinstance(values, list) and 0 <= index < len(values):
        return values[index]
    return None


def hourly_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Soatlik qatorlarni datetime bilan boyitilgan lug‘atlar ro‘yxatida qaytaradi."""
    tz_name = forecast_tz(data)
    series = _series(data, "hourly")
    times = series.get("time") or []
    rows: list[dict[str, Any]] = []
    for idx, time_value in enumerate(times):
        dt = parse_forecast_time(time_value, tz_name)
        if dt is None:
            continue
        rows.append({
            "time": dt,
            "temperature": to_float(_at(series, "temperature_2m", idx)),
            "apparent_temperature": to_float(_at(series, "apparent_temperature", idx)),
            "humidity": to_float(_at(series, "relative_humidity_2m", idx)),
            "precipitation_probability": to_int(_at(series, "precipitation_probability", idx), 0) or 0,
            "precipitation": to_float(_at(series, "precipitation", idx), 0.0) or 0.0,
            "rain": to_float(_at(series, "rain", idx), 0.0) or 0.0,
            "showers": to_float(_at(series, "showers", idx), 0.0) or 0.0,
            "snowfall": to_float(_at(series, "snowfall", idx), 0.0) or 0.0,
            "snow_depth": to_float(_at(series, "snow_depth", idx), 0.0) or 0.0,
            "weather_code": to_int(_at(series, "weather_code", idx), 0) or 0,
            "cloud_cover": to_float(_at(series, "cloud_cover", idx)),
            "visibility": to_float(_at(series, "visibility", idx)),
            "wind_speed": to_float(_at(series, "wind_speed_10m", idx)),
            "wind_gusts": to_float(_at(series, "wind_gusts_10m", idx)),
            "wind_direction": to_float(_at(series, "wind_direction_10m", idx)),
            "pressure": to_float(_at(series, "pressure_msl", idx)),
            "freezing_level": to_float(_at(series, "freezing_level_height", idx)),
            "is_day": to_int(_at(series, "is_day", idx), 1) or 0,
        })
    return rows


def current_row(data: dict[str, Any]) -> dict[str, Any]:
    """Joriy ob-havo blokini yagona formatga keltiradi."""
    tz_name = forecast_tz(data)
    cur = data.get("current") or {}
    return {
        "time": parse_forecast_time(cur.get("time"), tz_name) or datetime.now(get_zone(tz_name)),
        "temperature": to_float(cur.get("temperature_2m")),
        "apparent_temperature": to_float(cur.get("apparent_temperature")),
        "humidity": to_float(cur.get("relative_humidity_2m")),
        "is_day": to_int(cur.get("is_day"), 1) or 0,
        "precipitation": to_float(cur.get("precipitation"), 0.0) or 0.0,
        "rain": to_float(cur.get("rain"), 0.0) or 0.0,
        "showers": to_float(cur.get("showers"), 0.0) or 0.0,
        "snowfall": to_float(cur.get("snowfall"), 0.0) or 0.0,
        "weather_code": to_int(cur.get("weather_code"), 0) or 0,
        "cloud_cover": to_float(cur.get("cloud_cover")),
        "pressure": to_float(cur.get("pressure_msl")),
        "surface_pressure": to_float(cur.get("surface_pressure")),
        "wind_speed": to_float(cur.get("wind_speed_10m")),
        "wind_gusts": to_float(cur.get("wind_gusts_10m")),
        "wind_direction": to_float(cur.get("wind_direction_10m")),
        "_raw": cur,
    }


def daily_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Kunlik prognoz qatorlarini qaytaradi."""
    tz_name = forecast_tz(data)
    series = _series(data, "daily")
    times = series.get("time") or []
    rows: list[dict[str, Any]] = []
    for idx, date_value in enumerate(times):
        date_str = str(date_value)[:10]
        sunrise = parse_forecast_time(_at(series, "sunrise", idx), tz_name)
        sunset = parse_forecast_time(_at(series, "sunset", idx), tz_name)
        rows.append({
            "date": date_str,
            "weather_code": to_int(_at(series, "weather_code", idx), 0) or 0,
            "temp_max": to_float(_at(series, "temperature_2m_max", idx)),
            "temp_min": to_float(_at(series, "temperature_2m_min", idx)),
            "feels_max": to_float(_at(series, "apparent_temperature_max", idx)),
            "feels_min": to_float(_at(series, "apparent_temperature_min", idx)),
            "sunrise": sunrise,
            "sunset": sunset,
            "daylight_seconds": to_float(_at(series, "daylight_duration", idx)),
            "uv_index_max": to_float(_at(series, "uv_index_max", idx)),
            "precipitation_sum": to_float(_at(series, "precipitation_sum", idx), 0.0) or 0.0,
            "rain_sum": to_float(_at(series, "rain_sum", idx), 0.0) or 0.0,
            "showers_sum": to_float(_at(series, "showers_sum", idx), 0.0) or 0.0,
            "snowfall_sum": to_float(_at(series, "snowfall_sum", idx), 0.0) or 0.0,
            "precipitation_hours": to_float(_at(series, "precipitation_hours", idx), 0.0) or 0.0,
            "precipitation_probability_max": to_int(_at(series, "precipitation_probability_max", idx), 0) or 0,
            "wind_speed_max": to_float(_at(series, "wind_speed_10m_max", idx)),
            "wind_gusts_max": to_float(_at(series, "wind_gusts_10m_max", idx)),
            "wind_direction_dominant": to_float(_at(series, "wind_direction_10m_dominant", idx)),
            "shortwave_radiation_sum": to_float(_at(series, "shortwave_radiation_sum", idx)),
        })
    return rows


def find_daily(data: dict[str, Any], day: str) -> dict[str, Any] | None:
    for row in daily_rows(data):
        if row["date"] == day:
            return row
    return None


def hours_between(rows: list[dict[str, Any]], start: datetime, end: datetime) -> list[dict[str, Any]]:
    """[start, end) oralig‘idagi soatlik qatorlar."""
    return [row for row in rows if start <= row["time"] < end]
