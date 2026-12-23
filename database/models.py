"""Ma’lumotlar bazasi yozuvlari uchun dataklasslar."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class User:
    user_id: int
    username: str | None = None
    first_name: str = ""
    last_name: str | None = None
    language_code: str = "uz"
    is_blocked: bool = False
    created_at: str | None = None
    updated_at: str | None = None
    last_seen_at: str | None = None

    @property
    def full_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name or "") if part).strip() or "Foydalanuvchi"


@dataclass(slots=True)
class UserSettings:
    user_id: int
    units: str = "metric"
    notify_enabled: int = 1
    rain_alerts: int = 1
    snow_alerts: int = 1
    mixed_alerts: int = 1
    thunderstorm_alerts: int = 1
    wind_alerts: int = 1
    fog_alerts: int = 1
    freeze_alerts: int = 1
    heat_alerts: int = 1
    cold_alerts: int = 1
    air_quality_alerts: int = 1
    daily_report: int = 1
    evening_report: int = 1
    daily_time: str = "07:00"
    evening_time: str = "20:00"
    news_alerts: int = 0
    updated_at: str | None = None


@dataclass(slots=True)
class Location:
    user_id: int
    city_name: str
    latitude: float
    longitude: float
    country: str | None = None
    admin1: str | None = None
    timezone: str = "Asia/Tashkent"
    updated_at: str | None = None

    @property
    def city_key(self) -> str:
        return f"{float(self.latitude):.3f},{float(self.longitude):.3f}"


@dataclass(slots=True)
class PrecipEvent:
    id: int | None
    city_key: str
    latitude: float
    longitude: float
    event_type: str
    start_time: datetime
    end_time: datetime
    probability: int
    expected_amount: float
    amount_unit: str
    active: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Hazard:
    hazard_type: str
    start: datetime
    end: datetime
    peak: float
    label: str
    severity: str = "moderate"
    details: dict[str, Any] = field(default_factory=dict)
