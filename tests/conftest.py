"""Pytest uchun umumiy fixture va yordamchi funksiyalar (Meteora AI)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetChat

from config import Settings
from database.db import Database
from database.repository import Repository

TASHKENT = ZoneInfo("Asia/Tashkent")
TEST_TOKEN = "123456789:AAH_test_token_for_pytest_only_0123456789"
OWNER_ID = 111
USER_ID = 222
OTHER_USER_ID = 333


def local_dt(year: int = 2026, month: int = 6, day: int = 15, hour: int = 12, minute: int = 0) -> datetime:
    """Toshkent vaqtidagi tz-aware datetime."""
    return datetime(year, month, day, hour, minute, tzinfo=TASHKENT)


def to_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc)


HOUR_DEFAULTS: dict[str, Any] = {
    "temperature_2m": 24.0,
    "apparent_temperature": 24.0,
    "relative_humidity_2m": 45,
    "precipitation_probability": 0,
    "precipitation": 0.0,
    "rain": 0.0,
    "showers": 0.0,
    "snowfall": 0.0,
    "snow_depth": 0.0,
    "weather_code": 1,
    "cloud_cover": 15.0,
    "visibility": 20000.0,
    "wind_speed_10m": 10.0,
    "wind_gusts_10m": 16.0,
    "wind_direction_10m": 90.0,
    "pressure_msl": 1012.0,
    "freezing_level_height": 3500.0,
    "is_day": 1,
}

DAY_DEFAULTS: dict[str, Any] = {
    "weather_code": 1,
    "temperature_2m_max": 28.0,
    "temperature_2m_min": 16.0,
    "apparent_temperature_max": 27.0,
    "apparent_temperature_min": 15.0,
    "daylight_duration": 52800.0,
    "uv_index_max": 7.0,
    "precipitation_sum": 0.0,
    "rain_sum": 0.0,
    "showers_sum": 0.0,
    "snowfall_sum": 0.0,
    "precipitation_hours": 0.0,
    "precipitation_probability_max": 0,
    "wind_speed_10m_max": 14.0,
    "wind_gusts_10m_max": 24.0,
    "wind_direction_10m_dominant": 90.0,
    "shortwave_radiation_sum": 22.0,
}


def make_forecast(
    now_local: datetime,
    *,
    days: int = 16,
    hour_overrides: dict[int, dict[str, Any]] | None = None,
    day_overrides: dict[int, dict[str, Any]] | None = None,
    current: dict[str, Any] | None = None,
    timezone_name: str = "Asia/Tashkent",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Open-Meteo Forecast API ga o‘xshash sintetik javob yasaydi.

    `hour_overrides` kalitlari — bugungi mahalliy yarim tundan boshlab soat indeksi
    (masalan, 12:00 uchun 12). `day_overrides` kalitlari — kun indeksi.
    """
    day0 = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    total_hours = days * 24
    hourly: dict[str, list[Any]] = {key: [] for key in HOUR_DEFAULTS}
    hourly["time"] = []
    hour_overrides = hour_overrides or {}

    for idx in range(total_hours):
        moment = day0 + timedelta(hours=idx)
        local_hour = moment.hour
        values = dict(HOUR_DEFAULTS)
        values["is_day"] = 1 if 6 <= local_hour < 20 else 0
        values["temperature_2m"] = 18.0 if local_hour < 6 else 24.0
        values["apparent_temperature"] = values["temperature_2m"]
        if idx % 3 == 0:
            values["wind_direction_10m"] = 180.0
        values.update(hour_overrides.get(idx, {}))
        hourly["time"].append(moment.strftime("%Y-%m-%dT%H:%M"))
        for key in HOUR_DEFAULTS:
            hourly[key].append(values[key])

    daily: dict[str, list[Any]] = {key: [] for key in DAY_DEFAULTS}
    daily["time"] = []
    daily["sunrise"] = []
    daily["sunset"] = []
    day_overrides = day_overrides or {}
    for day_index in range(days):
        day_value = day0 + timedelta(days=day_index)
        values = dict(DAY_DEFAULTS)
        values["temperature_2m_max"] = max(values["temperature_2m_max"], 28.0)
        values.update(day_overrides.get(day_index, {}))
        daily["time"].append(day_value.strftime("%Y-%m-%d"))
        daily["sunrise"].append(f"{day_value.strftime('%Y-%m-%d')}T04:50")
        daily["sunset"].append(f"{day_value.strftime('%Y-%m-%d')}T19:30")
        for key in DAY_DEFAULTS:
            daily[key].append(values[key])

    cur: dict[str, Any] = {
        "time": now_local.strftime("%Y-%m-%dT%H:%M"),
        "temperature_2m": 24.0,
        "relative_humidity_2m": 45,
        "apparent_temperature": 24.0,
        "is_day": 1,
        "precipitation": 0.0,
        "rain": 0.0,
        "showers": 0.0,
        "snowfall": 0.0,
        "weather_code": 1,
        "cloud_cover": 20,
        "pressure_msl": 1012.0,
        "surface_pressure": 1005.0,
        "wind_speed_10m": 10.0,
        "wind_direction_10m": 90.0,
        "wind_gusts_10m": 15.0,
    }
    cur.update(current or {})

    data: dict[str, Any] = {
        "latitude": 41.31,
        "longitude": 69.24,
        "timezone": timezone_name,
        "utc_offset_seconds": 18000,
        "current": cur,
        "hourly": hourly,
        "daily": daily,
        "current_units": {
            "temperature_2m": "°C",
            "wind_speed_10m": "km/h",
            "precipitation": "mm",
        },
        "hourly_units": {"temperature_2m": "°C", "precipitation": "mm", "snowfall": "cm"},
        "daily_units": {"temperature_2m_max": "°C", "precipitation_sum": "mm"},
    }
    if meta is not None:
        data["_meta"] = meta
    return data


def make_air_raw(aqi: int | None = 42, *, pm2_5: float = 12.0, pm10: float = 20.0) -> dict[str, Any]:
    return {
        "latitude": 41.31,
        "longitude": 69.24,
        "timezone": "Asia/Tashkent",
        "current": {
            "time": "2026-06-15T12:00",
            "pm2_5": pm2_5,
            "pm10": pm10,
            "ozone": 60.0,
            "nitrogen_dioxide": 15.0,
            "carbon_monoxide": 210.0,
            "us_aqi": aqi,
            "us_aqi_pm2_5": aqi,
            "us_aqi_pm10": None,
            "us_aqi_ozone": None,
            "us_aqi_nitrogen_dioxide": None,
            "us_aqi_carbon_monoxide": None,
        },
        "current_units": {"us_aqi": "USAQI", "pm2_5": "μg/m³", "pm10": "μg/m³"},
    }


def make_rain_hour(*, probability: int = 80, rain_mm: float = 1.2, code: int = 63) -> dict[str, Any]:
    return {
        "weather_code": code,
        "precipitation_probability": probability,
        "precipitation": rain_mm,
        "rain": rain_mm,
        "showers": 0.0,
        "snowfall": 0.0,
        "temperature_2m": 18.0,
    }


def make_snow_hour(*, probability: int = 75, snow_cm: float = 0.6, code: int = 71, temp: float = -3.0) -> dict[str, Any]:
    return {
        "weather_code": code,
        "precipitation_probability": probability,
        "precipitation": snow_cm,
        "rain": 0.0,
        "showers": 0.0,
        "snowfall": snow_cm,
        "temperature_2m": temp,
    }


class FakeBot:
    """Telegram Bot ning test uchun yengil taqlidi."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.photos: list[dict[str, Any]] = []
        self.edits: list[dict[str, Any]] = []
        self.commands: list[Any] = []
        self.member_status: dict[Any, str] = {}
        self.member_error: BaseException | None = None
        self.member_calls: list[tuple[Any, int]] = []
        self.chats: dict[Any, Any] = {}
        self.chat_errors: dict[Any, BaseException] = {}
        self.fail_for: set[int] = set()
        self.id = 999
        self.username = "meteora_test_bot"
        self.first_name = "Meteora AI"
        self.full_name = "Meteora AI"

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> Any:
        if chat_id in self.fail_for:
            raise RuntimeError("yuborib bo‘lmadi")
        self.messages.append({"chat_id": chat_id, "text": text, **kwargs})
        return SimpleNamespace(message_id=len(self.messages), chat=SimpleNamespace(id=chat_id))

    async def send_photo(self, chat_id: int, photo: str, caption: str | None = None, **kwargs: Any) -> Any:
        if chat_id in self.fail_for:
            raise RuntimeError("yuborib bo‘lmadi")
        self.photos.append({"chat_id": chat_id, "photo": photo, "caption": caption, **kwargs})
        return SimpleNamespace(message_id=1000 + len(self.photos), chat=SimpleNamespace(id=chat_id))

    async def edit_message_text(self, text: str, chat_id: int | None = None, message_id: int | None = None, **kwargs: Any) -> Any:
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, **kwargs})
        return SimpleNamespace(message_id=message_id or 0)

    async def get_chat_member(self, chat_id: Any, user_id: int) -> Any:
        self.member_calls.append((chat_id, user_id))
        if self.member_error is not None:
            raise self.member_error
        status = self.member_status.get((chat_id, user_id), self.member_status.get(user_id, "left"))
        return SimpleNamespace(status=status, is_member=status == "member")

    async def get_chat(self, chat_id: Any) -> Any:
        if chat_id in self.chat_errors:
            raise self.chat_errors[chat_id]
        if chat_id not in self.chats:
            raise TelegramBadRequest(GetChat(chat_id=chat_id), "Bad Request: chat not found")
        return self.chats[chat_id]

    async def get_me(self) -> Any:
        return SimpleNamespace(id=self.id, username=self.username, first_name=self.first_name, full_name=self.full_name)

    async def set_my_commands(self, commands: list[Any], **kwargs: Any) -> bool:
        self.commands.append({"commands": commands, **kwargs})
        return True


class FakeWeatherService:
    def __init__(self, forecast: Any = None, error: BaseException | None = None, marine: Any = None) -> None:
        self.forecast = forecast
        self.error = error
        self.marine = marine
        self.calls = 0

    async def get_forecast(self, latitude: float, longitude: float, ttl: int = 600) -> dict[str, Any]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.forecast

    async def get_marine(self, latitude: float, longitude: float, ttl: int = 1800) -> Any:
        if isinstance(self.marine, BaseException):
            raise self.marine
        return self.marine


class FakeAirService:
    def __init__(self, air: Any = None, error: BaseException | None = None) -> None:
        self.air = air
        self.error = error
        self.calls = 0

    async def get_current(self, latitude: float, longitude: float, ttl: int = 900) -> dict[str, Any]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.air


class FakeApi:
    """LLM so‘rovlari uchun ApiClient taqlidi."""

    def __init__(self, response: Any = None, error: BaseException | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def post_json(self, service: str, url: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"service": service, "url": url, "payload": payload, **kwargs})
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        bot_token=TEST_TOKEN,
        admin_ids=(OWNER_ID,),
        data_dir=tmp_path / "data",
        env="test",
        log_level="WARNING",
        keepalive_enabled=False,
    )


@pytest.fixture
async def db(settings: Settings):
    database = Database(settings.db_path, settings.backup_dir)
    await database.initialize()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def repo(db: Database, settings: Settings) -> Repository:
    repository = Repository(db)
    await repository.seed_defaults(settings.admin_ids)
    return repository


async def add_user_with_location(
    repo: Repository,
    user_id: int = USER_ID,
    *,
    city: str = "Toshkent",
    latitude: float = 41.31,
    longitude: float = 69.24,
    timezone_name: str = "Asia/Tashkent",
    settings_overrides: dict[str, Any] | None = None,
) -> None:
    """Foydalanuvchini sozlamalari va joylashuvi bilan bazaga qo‘shadi."""
    await repo.ensure_user(user_id=user_id, username=f"user{user_id}", first_name="Test")
    if settings_overrides:
        await repo.update_user_settings(user_id, **settings_overrides)
    await repo.set_user_location(
        user_id, city, latitude, longitude, "UZ", "Toshkent", timezone_name=timezone_name
    )
