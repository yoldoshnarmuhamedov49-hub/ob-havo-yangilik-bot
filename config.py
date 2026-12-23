"""Meteora AI konfiguratsiyasi.

Barcha maxfiy ma'lumotlar (Telegram tokeni, AI API kaliti) faqat muhit
o'zgaruvchilari yoki `.env` faylidan o'qiladi va hech qachon logga yozilmaydi.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
TOKEN_PATTERN = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{20,}$")

DEFAULT_WEATHER_API_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"
DEFAULT_AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
DEFAULT_MARINE_API_URL = "https://marine-api.open-meteo.com/v1/marine"
DEFAULT_REVERSE_GEOCODING_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"


class ConfigError(RuntimeError):
    """Konfiguratsiya xatosi."""


def _as_bool(value: str | bool | None, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "ha", "y"}


def _as_int(value: str | int | None, default: int) -> int:
    try:
        return int(str(value).strip()) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _parse_admin_ids(raw: str | None) -> tuple[int, ...]:
    ids: list[int] = []
    for chunk in (raw or "").replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.isdigit():
            uid = int(chunk)
            if uid not in ids:
                ids.append(uid)
    return tuple(ids)


@dataclass(slots=True)
class Settings:
    """Ilova sozlamalari."""

    bot_token: str
    admin_ids: tuple[int, ...] = field(default_factory=tuple)
    data_dir: Path = field(default_factory=lambda: BASE_DIR / "data")
    db_path: Path | None = None
    backup_dir: Path | None = None
    log_dir: Path | None = None
    web_host: str = "0.0.0.0"
    port: int = 8080
    render_external_url: str = ""
    keepalive_enabled: bool = True
    keepalive_interval_seconds: int = 300
    request_timeout_seconds: int = 20
    default_timezone: str = "Asia/Tashkent"
    log_level: str = "INFO"
    ai_api_key: str = ""
    ai_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    ai_model: str = "gemini-2.5-flash"
    ai_provider: str = "openai"
    weather_api_url: str = DEFAULT_WEATHER_API_URL
    geocoding_api_url: str = DEFAULT_GEOCODING_API_URL
    air_quality_api_url: str = DEFAULT_AIR_QUALITY_API_URL
    marine_api_url: str = DEFAULT_MARINE_API_URL
    reverse_geocoding_url: str = DEFAULT_REVERSE_GEOCODING_URL
    env: str = "production"

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if self.db_path is None:
            self.db_path = self.data_dir / "meteora.db"
        else:
            self.db_path = Path(self.db_path)
        if self.backup_dir is None:
            self.backup_dir = self.data_dir / "backups"
        else:
            self.backup_dir = Path(self.backup_dir)
        if self.log_dir is None:
            self.log_dir = self.data_dir / "logs"
        else:
            self.log_dir = Path(self.log_dir)
        self.port = int(self.port)
        self.keepalive_interval_seconds = max(60, int(self.keepalive_interval_seconds))
        self.request_timeout_seconds = max(3, int(self.request_timeout_seconds))
        self.render_external_url = (self.render_external_url or "").rstrip("/")

    def ensure_dirs(self) -> None:
        """Kerakli papkalarni yaratadi."""
        for folder in (self.data_dir, self.backup_dir, self.log_dir, self.db_path.parent):
            folder.mkdir(parents=True, exist_ok=True)

    def secret_values(self) -> Iterable[str]:
        """Loglarda yashirilishi kerak bo'lgan qiymatlar."""
        for value in (self.bot_token, self.ai_api_key):
            if value and len(value) >= 6:
                yield value


def load_settings(env_file: str | os.PathLike[str] | None = None) -> Settings:
    """Muhit o'zgaruvchilaridan sozlamalarni yuklaydi."""
    dotenv_path = Path(env_file) if env_file else BASE_DIR / ".env"
    if dotenv_path.exists():
        load_dotenv(dotenv_path=dotenv_path, override=False)

    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        raise ConfigError("BOT_TOKEN muhit o'zgaruvchisi topilmadi. .env faylini to'ldiring.")
    if not TOKEN_PATTERN.match(token):
        raise ConfigError("BOT_TOKEN formati noto'g'ri. @BotFather bergan tokenni tekshiring.")

    admin_ids = _parse_admin_ids(os.getenv("ADMIN_ID") or os.getenv("ADMIN_IDS"))
    if not admin_ids:
        raise ConfigError("ADMIN_ID muhit o'zgaruvchisi topilmadi yoki noto'g'ri.")

    raw_data_dir = (os.getenv("DATA_DIR") or "").strip()
    data_dir = Path(raw_data_dir) if raw_data_dir else BASE_DIR / "data"
    raw_db_path = (os.getenv("DB_PATH") or "").strip()

    settings = Settings(
        bot_token=token,
        admin_ids=admin_ids,
        data_dir=data_dir,
        db_path=Path(raw_db_path) if raw_db_path else None,
        web_host=(os.getenv("WEB_HOST") or "0.0.0.0").strip(),
        port=_as_int(os.getenv("PORT"), 8080),
        render_external_url=(os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/"),
        keepalive_enabled=_as_bool(os.getenv("KEEPALIVE_ENABLED"), True),
        keepalive_interval_seconds=_as_int(os.getenv("KEEPALIVE_INTERVAL_SECONDS"), 300),
        request_timeout_seconds=_as_int(os.getenv("REQUEST_TIMEOUT_SECONDS"), 20),
        default_timezone=(os.getenv("DEFAULT_TIMEZONE") or "Asia/Tashkent").strip(),
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        ai_api_key=(os.getenv("AI_API_KEY") or "").strip(),
        ai_base_url=(os.getenv("AI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai/").strip().rstrip("/"),
        ai_model=(os.getenv("AI_MODEL") or "gemini-2.5-flash").strip(),
        ai_provider=(os.getenv("AI_PROVIDER") or "openai").strip().lower(),
        weather_api_url=(os.getenv("WEATHER_API_URL") or DEFAULT_WEATHER_API_URL),
        geocoding_api_url=(os.getenv("GEOCODING_API_URL") or DEFAULT_GEOCODING_API_URL),
        air_quality_api_url=(os.getenv("AIR_QUALITY_API_URL") or DEFAULT_AIR_QUALITY_API_URL),
        marine_api_url=(os.getenv("MARINE_API_URL") or DEFAULT_MARINE_API_URL),
        reverse_geocoding_url=(os.getenv("REVERSE_GEOCODING_URL") or DEFAULT_REVERSE_GEOCODING_URL),
        env=(os.getenv("ENVIRONMENT") or "production").strip().lower(),
    )
    return settings
