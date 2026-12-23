"""Meteora AI uchun ma’lumotlar bazasi repozitoriysi (barcha SQL so‘rovlar shu yerda)."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from database.db import Database
from utils.constants import (
    AI_DEFAULT_MAX_REQUESTS_PER_DAY,
    AI_DEFAULT_SYSTEM_PROMPT,
    DEFAULT_BOT_SETTINGS,
    DEFAULT_NEWS_SOURCES,
    DEFAULT_USER_SETTINGS,
    ROLE_DEFINITIONS,
    SETTING_BY_KEY,
    USER_BOOL_SETTINGS,
    parse_bool,
)
from utils.helpers import parse_csv_ints, validate_time_str
from utils.time_utils import iso_utc, now_utc, parse_utc

logger = logging.getLogger(__name__)

# Ishonchli ustun nomlari (SQL in'ektsiyasining oldini olish uchun)
USER_SETTING_COLUMNS = frozenset({
    "units", "notify_enabled", "rain_alerts", "snow_alerts", "mixed_alerts", "thunderstorm_alerts",
    "wind_alerts", "fog_alerts", "freeze_alerts", "heat_alerts", "cold_alerts", "air_quality_alerts",
    "daily_report", "evening_report", "daily_time", "evening_time", "news_alerts",
})
AI_SETTING_COLUMNS = frozenset({
    "enabled", "provider", "base_url", "model", "system_prompt", "max_requests_per_day",
    "temperature",
})
NEWS_SOURCE_COLUMNS = frozenset({"name", "url", "category", "language", "enabled"})
ADMIN_LOG_ACTIONS_UZ = "admin_amali"


def _json_loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _bool_int(value: Any) -> int:
    return 1 if parse_bool(value) else 0


class Repository:
    """Barcha biznes-so‘rovlar uchun yagona kirish nuqtasi."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ==================================================================
    # BOSHLANG‘ICH SOZLAMALAR
    # ==================================================================
    async def seed_defaults(
        self,
        owner_ids: Iterable[int] = (),
        ai_defaults: dict[str, Any] | None = None,
    ) -> None:
        now = iso_utc()
        async with self.db.transaction() as conn:
            for role in ROLE_DEFINITIONS:
                await conn.execute(
                    "INSERT OR IGNORE INTO admin_roles(code, name_uz, permissions, created_at) VALUES (?, ?, ?, ?)",
                    (role["code"], role["name_uz"], json.dumps(role["permissions"], ensure_ascii=False), now),
                )
            for key, value in DEFAULT_BOT_SETTINGS.items():
                await conn.execute(
                    "INSERT OR IGNORE INTO bot_settings(key, value, updated_at) VALUES (?, ?, ?)",
                    (key, value, now),
                )
            ai_defaults = ai_defaults or {}
            await conn.execute(
                """
                INSERT OR IGNORE INTO ai_settings(
                    id, enabled, provider, base_url, model, system_prompt, max_requests_per_day, temperature,
                    updated_at, updated_by
                ) VALUES (1, 1, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    str(ai_defaults.get("provider", "openai")),
                    str(ai_defaults.get("base_url", "https://generativelanguage.googleapis.com/v1beta/openai/")),
                    str(ai_defaults.get("model", "gemini-2.5-flash")),
                    str(ai_defaults.get("system_prompt", AI_DEFAULT_SYSTEM_PROMPT)),
                    int(ai_defaults.get("max_requests_per_day", AI_DEFAULT_MAX_REQUESTS_PER_DAY)),
                    float(ai_defaults.get("temperature", 0.3)),
                    now,
                ),
            )
            for name, url, category, language in DEFAULT_NEWS_SOURCES:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO news_sources(name, url, category, language, enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (name, url, category, language, now, now),
                )
            owner_role = await (await conn.execute("SELECT id FROM admin_roles WHERE code = 'owner'")).fetchone()
            if owner_role:
                for owner_id in owner_ids:
                    owner_id = int(owner_id)
                    existing = await (await conn.execute("SELECT role_id FROM admins WHERE user_id = ?", (owner_id,))).fetchone()
                    if existing is None:
                        await conn.execute(
                            "INSERT INTO admins(user_id, role_id, added_by, is_active, created_at, updated_at) VALUES (?, ?, 0, 1, ?, ?)",
                            (owner_id, owner_role["id"], now, now),
                        )
                    else:
                        await conn.execute(
                            "UPDATE admins SET role_id = ?, is_active = 1, updated_at = ? WHERE user_id = ?",
                            (owner_role["id"], now, owner_id),
                        )

    # ==================================================================
    # GLOBAL SOZLAMALAR
    # ==================================================================
    async def get_bot_settings(self) -> dict[str, Any]:
        rows = await self.db.fetchall("SELECT key, value FROM bot_settings")
        raw: dict[str, Any] = dict(DEFAULT_BOT_SETTINGS)
        for row in rows:
            raw[row["key"]] = row["value"]
        typed: dict[str, Any] = {}
        for key, spec in SETTING_BY_KEY.items():
            value = raw.get(key, spec.default)
            try:
                if spec.kind == "bool":
                    typed[key] = 1 if parse_bool(value) else 0
                elif spec.kind == "int":
                    typed[key] = int(float(value))
                elif spec.kind == "float":
                    typed[key] = float(value)
                elif spec.kind == "csv_int":
                    typed[key] = parse_csv_ints(str(value), int(spec.min_value or 0), int(spec.max_value or 1440))
                else:
                    typed[key] = str(value)
            except (TypeError, ValueError):
                typed[key] = spec.default if not isinstance(spec.default, list) else parse_csv_ints(str(spec.default))
        return typed

    async def get_raw_bot_settings(self) -> dict[str, str]:
        rows = await self.db.fetchall("SELECT key, value FROM bot_settings")
        raw = dict(DEFAULT_BOT_SETTINGS)
        raw.update({row["key"]: row["value"] for row in rows})
        return raw

    async def set_bot_setting(self, key: str, value: Any, updated_by: int | None = None) -> None:
        if key not in SETTING_BY_KEY:
            raise ValueError("Noma’lum sozlama kaliti.")
        await self.db.execute(
            """
            INSERT INTO bot_settings(key, value, updated_at, updated_by) VALUES (?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
            """,
            (key, str(value), iso_utc(), updated_by),
        )

    # ==================================================================
    # FOYDALANUVCHILAR
    # ==================================================================
    async def ensure_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        language_code: str | None = None,
    ) -> dict[str, Any]:
        now = iso_utc()
        existing = await self.db.fetchone("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
        if existing is None:
            async with self.db.transaction() as conn:
                await conn.execute(
                    """
                    INSERT INTO users(user_id, username, first_name, last_name, language_code, created_at, updated_at, last_seen_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, username, first_name or "", last_name, language_code or "uz", now, now, now),
                )
                raw = await self.get_raw_bot_settings()
                defaults = dict(DEFAULT_USER_SETTINGS)
                defaults["daily_time"] = raw.get("daily_default_time", defaults["daily_time"])
                defaults["evening_time"] = raw.get("evening_default_time", defaults["evening_time"])
                columns = list(defaults.keys())
                placeholders = ", ".join("?" for _ in columns)
                await conn.execute(
                    f"INSERT OR IGNORE INTO user_settings(user_id, {', '.join(columns)}, updated_at) VALUES (?, {placeholders}, ?)",
                    (user_id, *[defaults[c] for c in columns], now),
                )
        else:
            await self.db.execute(
                """
                UPDATE users SET
                    username = COALESCE(?, username),
                    first_name = COALESCE(?, first_name),
                    last_name = COALESCE(?, last_name),
                    language_code = COALESCE(?, language_code),
                    updated_at = ?, last_seen_at = ?
                WHERE user_id = ?
                """,
                (username, first_name, last_name, language_code, now, now, user_id),
            )
        await self.ensure_user_settings(user_id)
        return await self.get_user(user_id)  # type: ignore[return-value]

    async def ensure_user_settings(self, user_id: int) -> None:
        row = await self.db.fetchone("SELECT user_id FROM user_settings WHERE user_id = ?", (user_id,))
        if row:
            return
        now = iso_utc()
        raw = await self.get_raw_bot_settings()
        defaults = dict(DEFAULT_USER_SETTINGS)
        defaults["daily_time"] = raw.get("daily_default_time", defaults["daily_time"])
        defaults["evening_time"] = raw.get("evening_default_time", defaults["evening_time"])
        columns = list(defaults.keys())
        placeholders = ", ".join("?" for _ in columns)
        await self.db.execute(
            f"INSERT OR IGNORE INTO user_settings(user_id, {', '.join(columns)}, updated_at) VALUES (?, {placeholders}, ?)",
            (user_id, *[defaults[c] for c in columns], now),
        )

    async def touch_user(self, user_id: int) -> None:
        await self.db.execute("UPDATE users SET last_seen_at = ?, updated_at = ? WHERE user_id = ?", (iso_utc(), iso_utc(), user_id))

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))

    async def get_user_settings(self, user_id: int) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
        if row is None:
            await self.ensure_user_settings(user_id)
            row = await self.db.fetchone("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
        return row or {"user_id": user_id, **DEFAULT_USER_SETTINGS}

    async def update_user_settings(self, user_id: int, **fields: Any) -> dict[str, Any]:
        if not fields:
            return await self.get_user_settings(user_id)
        await self.ensure_user_settings(user_id)
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in USER_SETTING_COLUMNS:
                raise ValueError(f"Noma’lum foydalanuvchi sozlamasi: {key}")
            if key == "units":
                if value not in ("metric", "imperial"):
                    raise ValueError("O‘lchov birligi metric yoki imperial bo‘lishi kerak.")
                clean[key] = value
            elif key in ("daily_time", "evening_time"):
                clean[key] = validate_time_str(str(value))
            elif key in USER_BOOL_SETTINGS:
                clean[key] = _bool_int(value)
            else:
                clean[key] = value
        if not clean:
            return await self.get_user_settings(user_id)
        clean["updated_at"] = iso_utc()
        assignments = ", ".join(f"{col} = ?" for col in clean)
        await self.db.execute(
            f"UPDATE user_settings SET {assignments} WHERE user_id = ?",
            (*clean.values(), user_id),
        )
        return await self.get_user_settings(user_id)

    async def toggle_user_setting(self, user_id: int, key: str) -> bool:
        if key not in USER_SETTING_COLUMNS or key not in USER_BOOL_SETTINGS:
            raise ValueError("Bu sozlamani almashtirib bo‘lmaydi.")
        current = await self.get_user_settings(user_id)
        new_value = 0 if int(current.get(key, 0)) else 1
        await self.update_user_settings(user_id, **{key: new_value})
        return bool(new_value)

    async def set_user_location(
        self,
        user_id: int,
        city_name: str,
        latitude: float,
        longitude: float,
        country: str | None = None,
        admin1: str | None = None,
        timezone_name: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_user_settings(user_id)
        now = iso_utc()
        await self.db.execute(
            """
            INSERT INTO user_locations(user_id, city_name, country, admin1, latitude, longitude, timezone, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                city_name = excluded.city_name, country = excluded.country, admin1 = excluded.admin1,
                latitude = excluded.latitude, longitude = excluded.longitude, timezone = excluded.timezone,
                updated_at = excluded.updated_at
            """,
            (user_id, city_name, country, admin1, float(latitude), float(longitude), timezone_name or "Asia/Tashkent", now),
        )
        return await self.get_user_location(user_id)  # type: ignore[return-value]

    async def get_user_location(self, user_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM user_locations WHERE user_id = ?", (user_id,))

    async def update_location_timezone(self, user_id: int, timezone_name: str) -> None:
        await self.db.execute(
            """
            UPDATE user_locations SET timezone = ?, updated_at = ?
            WHERE user_id = ? AND (timezone IS NULL OR timezone != ?)
            """,
            (timezone_name, iso_utc(), user_id, timezone_name),
        )

    async def set_user_blocked(self, user_id: int, blocked: bool) -> None:
        await self.db.execute(
            "UPDATE users SET is_blocked = ?, updated_at = ? WHERE user_id = ?",
            (1 if blocked else 0, iso_utc(), user_id),
        )

    async def list_users(self, offset: int = 0, limit: int = 10) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            """
            SELECT u.*, l.city_name, l.timezone, s.units, s.notify_enabled
            FROM users u
            LEFT JOIN user_locations l ON l.user_id = u.user_id
            LEFT JOIN user_settings s ON s.user_id = u.user_id
            ORDER BY u.created_at DESC, u.user_id DESC LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )

    async def count_users(self) -> int:
        return int(await self.db.scalar("SELECT COUNT(*) FROM users", default=0))

    async def find_users_by_name(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        like = f"%{query.strip()}%"
        return await self.db.fetchall(
            """
            SELECT u.*, l.city_name FROM users u
            LEFT JOIN user_locations l ON l.user_id = u.user_id
            WHERE u.first_name LIKE ? COLLATE NOCASE
               OR COALESCE(u.last_name, '') LIKE ? COLLATE NOCASE
               OR COALESCE(u.username, '') LIKE ? COLLATE NOCASE
            ORDER BY u.last_seen_at DESC LIMIT ?
            """,
            (like, like, like, limit),
        )

    async def get_user_profile(self, user_id: int) -> dict[str, Any] | None:
        user = await self.get_user(user_id)
        if not user:
            return None
        user["settings"] = await self.get_user_settings(user_id)
        user["location"] = await self.get_user_location(user_id)
        user["subscriptions"] = await self.get_user_subscriptions(user_id)
        return user

    def _settings_from_joined_row(self, row: dict[str, Any]) -> dict[str, Any]:
        keys = [
            "units", "notify_enabled", "rain_alerts", "snow_alerts", "mixed_alerts",
            "thunderstorm_alerts", "wind_alerts", "fog_alerts", "freeze_alerts", "heat_alerts",
            "cold_alerts", "air_quality_alerts", "daily_report", "evening_report",
            "daily_time", "evening_time", "news_alerts",
        ]
        return {key: row.get(key) for key in keys}

    async def get_monitor_targets(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT u.user_id, u.username, u.first_name, u.last_name,
                   l.city_name, l.country, l.admin1, l.latitude, l.longitude, l.timezone,
                   s.units, s.notify_enabled, s.rain_alerts, s.snow_alerts, s.mixed_alerts,
                   s.thunderstorm_alerts, s.wind_alerts, s.fog_alerts, s.freeze_alerts,
                   s.heat_alerts, s.cold_alerts, s.air_quality_alerts, s.daily_report,
                   s.evening_report, s.daily_time, s.evening_time, s.news_alerts
            FROM users u
            JOIN user_settings s ON s.user_id = u.user_id
            JOIN user_locations l ON l.user_id = u.user_id
            WHERE u.is_blocked = 0 AND s.notify_enabled = 1
            ORDER BY u.user_id
            """
        )
        for row in rows:
            row["settings"] = self._settings_from_joined_row(row)
        return rows

    async def get_report_targets(self, report_type: str) -> list[dict[str, Any]]:
        """report_type: 'daily' yoki 'evening'."""
        if report_type not in ("daily", "evening"):
            raise ValueError("Hisobot turi noto‘g‘ri.")
        flag = "daily_report" if report_type == "daily" else "evening_report"
        time_col = "daily_time" if report_type == "daily" else "evening_time"
        rows = await self.db.fetchall(
            f"""
            SELECT u.user_id, u.username, u.first_name, u.last_name,
                   l.city_name, l.country, l.admin1, l.latitude, l.longitude, l.timezone,
                   s.units, s.notify_enabled, s.rain_alerts, s.snow_alerts, s.mixed_alerts,
                   s.thunderstorm_alerts, s.wind_alerts, s.fog_alerts, s.freeze_alerts,
                   s.heat_alerts, s.cold_alerts, s.air_quality_alerts, s.daily_report,
                   s.evening_report, s.daily_time, s.evening_time, s.news_alerts
            FROM users u
            JOIN user_settings s ON s.user_id = u.user_id
            JOIN user_locations l ON l.user_id = u.user_id
            WHERE u.is_blocked = 0 AND s.notify_enabled = 1 AND s.{flag} = 1
            ORDER BY u.user_id
            """
        )
        for row in rows:
            row["report_time"] = row[time_col]
            row["settings"] = self._settings_from_joined_row(row)
        return rows

    async def get_news_subscribers(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT u.user_id, u.first_name, u.username, s.units, l.timezone
            FROM users u JOIN user_settings s ON s.user_id = u.user_id
            LEFT JOIN user_locations l ON l.user_id = u.user_id
            WHERE u.is_blocked = 0 AND s.notify_enabled = 1 AND s.news_alerts = 1
            ORDER BY u.user_id
            """
        )
        return rows

    async def get_broadcast_recipients(self) -> list[int]:
        rows = await self.db.fetchall("SELECT user_id FROM users WHERE is_blocked = 0 ORDER BY user_id")
        return [int(r["user_id"]) for r in rows]

    # ==================================================================
    # STATISTIKA
    # ==================================================================
    async def get_stats(self) -> dict[str, Any]:
        now = now_utc()
        day_ago = iso_utc(now - timedelta(days=1))
        week_ago = iso_utc(now - timedelta(days=7))
        month_ago = iso_utc(now - timedelta(days=30))
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        totals = await self.db.fetchone(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN is_blocked = 1 THEN 1 ELSE 0 END) AS blocked,
                SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS today,
                SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS week,
                SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS month,
                SUM(CASE WHEN last_seen_at >= ? THEN 1 ELSE 0 END) AS active
            FROM users
            """,
            (iso_utc(today_start), week_ago, month_ago, week_ago),
        ) or {}
        channels_total = int(await self.db.scalar("SELECT COUNT(*) FROM required_channels WHERE enabled = 1", default=0))
        if channels_total:
            subscribed = int(await self.db.scalar(
                """
                SELECT COUNT(*) FROM users u WHERE u.is_blocked = 0 AND NOT EXISTS (
                    SELECT 1 FROM required_channels c
                    WHERE c.enabled = 1 AND NOT EXISTS (
                        SELECT 1 FROM subscriptions s
                        WHERE s.user_id = u.user_id AND s.channel_id = c.id AND s.status = 'subscribed'
                    )
                )
                """,
                default=0,
            ))
        else:
            subscribed = int(totals.get("total") or 0)
        cities = int(await self.db.scalar("SELECT COUNT(DISTINCT city_name) FROM user_locations", default=0))
        alerts_rain = int(await self.db.scalar(
            """
            SELECT COUNT(*) FROM precipitation_alert_log pal
            JOIN precipitation_events pe ON pe.id = pal.event_id WHERE pe.event_type = 'rain'
            """,
            default=0,
        ))
        alerts_snow = int(await self.db.scalar(
            """
            SELECT COUNT(*) FROM precipitation_alert_log pal
            JOIN precipitation_events pe ON pe.id = pal.event_id WHERE pe.event_type = 'snow'
            """,
            default=0,
        ))
        api_total = int(await self.db.scalar("SELECT COUNT(*) FROM api_logs", default=0))
        api_errors = int(await self.db.scalar("SELECT COUNT(*) FROM api_logs WHERE success = 0", default=0))
        reports = int(await self.db.scalar("SELECT COUNT(*) FROM daily_reports WHERE status = 'sent'", default=0)) + int(
            await self.db.scalar("SELECT COUNT(*) FROM evening_reports WHERE status = 'sent'", default=0)
        )
        broadcast_sent = int(await self.db.scalar("SELECT COALESCE(SUM(sent_count), 0) FROM broadcasts", default=0))
        weather_alert_count = int(await self.db.scalar("SELECT COUNT(*) FROM weather_alerts", default=0))
        precip_alert_count = int(await self.db.scalar("SELECT COUNT(*) FROM precipitation_alert_log", default=0))
        return {
            "total_users": int(totals.get("total") or 0),
            "new_today": int(totals.get("today") or 0),
            "new_week": int(totals.get("week") or 0),
            "new_month": int(totals.get("month") or 0),
            "active_users": int(totals.get("active") or 0),
            "blocked_users": int(totals.get("blocked") or 0),
            "subscribed_users": subscribed,
            "required_channels": channels_total,
            "active_cities": cities,
            "broadcast_messages": broadcast_sent,
            "report_messages": reports,
            "weather_alerts": weather_alert_count,
            "precip_alerts": precip_alert_count,
            "rain_alerts": alerts_rain,
            "snow_alerts": alerts_snow,
            "messages_sent": broadcast_sent + reports + weather_alert_count + precip_alert_count,
            "api_requests": api_total,
            "api_errors": api_errors,
            "today_new": int(totals.get("today") or 0),
        }

    # ==================================================================
    # ADMINLAR VA ROLLAR
    # ==================================================================
    async def get_role(self, code: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM admin_roles WHERE code = ?", (code,))
        if row:
            row["permissions"] = _json_loads(row["permissions"], [])
        return row

    async def list_roles(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM admin_roles ORDER BY id")
        for row in rows:
            row["permissions"] = _json_loads(row["permissions"], [])
        return rows

    async def get_admin(self, user_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            """
            SELECT a.user_id, a.role_id, a.added_by, a.is_active, a.created_at, a.updated_at,
                   r.code AS role_code, r.name_uz AS role_name, r.permissions
            FROM admins a JOIN admin_roles r ON r.id = a.role_id WHERE a.user_id = ?
            """,
            (user_id,),
        )
        if row:
            row["permissions"] = _json_loads(row["permissions"], [])
        return row

    async def is_admin(self, user_id: int) -> bool:
        admin = await self.get_admin(user_id)
        return bool(admin and int(admin["is_active"]) == 1)

    async def has_permission(self, user_id: int, permission: str) -> bool:
        admin = await self.get_admin(user_id)
        if not admin or int(admin["is_active"]) != 1:
            return False
        permissions = admin.get("permissions") or []
        return "*" in permissions or permission in permissions

    async def list_admins(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT a.user_id, a.role_id, a.added_by, a.is_active, a.created_at, a.updated_at,
                   r.code AS role_code, r.name_uz AS role_name, r.permissions,
                   u.first_name, u.last_name, u.username
            FROM admins a
            JOIN admin_roles r ON r.id = a.role_id
            LEFT JOIN users u ON u.user_id = a.user_id
            ORDER BY CASE WHEN r.code = 'owner' THEN 0 ELSE 1 END, a.created_at
            """
        )
        for row in rows:
            row["permissions"] = _json_loads(row["permissions"], [])
        return rows

    async def set_admin(self, user_id: int, role_code: str, added_by: int) -> None:
        if role_code == "owner":
            raise PermissionError("Asosiy administrator rolini bu yerdan belgilab bo‘lmaydi.")
        role = await self.get_role(role_code)
        if not role:
            raise ValueError("Bunday rol mavjud emas.")
        existing = await self.get_admin(user_id)
        if existing and existing["role_code"] == "owner":
            raise PermissionError("Asosiy administratorni o‘zgartirib bo‘lmaydi.")
        now = iso_utc()
        await self.db.execute(
            """
            INSERT INTO admins(user_id, role_id, added_by, is_active, created_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET role_id = excluded.role_id, is_active = 1, added_by = excluded.added_by,
                updated_at = excluded.updated_at
            """,
            (user_id, role["id"], added_by, now, now),
        )

    async def remove_admin(self, user_id: int) -> None:
        existing = await self.get_admin(user_id)
        if existing and existing["role_code"] == "owner":
            raise PermissionError("Asosiy administratorni o‘chirib bo‘lmaydi.")
        await self.db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))

    async def toggle_admin_active(self, user_id: int) -> bool:
        existing = await self.get_admin(user_id)
        if not existing:
            raise ValueError("Administrator topilmadi.")
        if existing["role_code"] == "owner":
            raise PermissionError("Asosiy administratorni vaqtincha o‘chirib bo‘lmaydi.")
        new_value = 0 if int(existing["is_active"]) else 1
        await self.db.execute("UPDATE admins SET is_active = ?, updated_at = ? WHERE user_id = ?", (new_value, iso_utc(), user_id))
        return bool(new_value)

    async def log_admin(self, admin_id: int, action: str, details: str = "") -> None:
        await self.db.execute(
            "INSERT INTO admin_logs(admin_id, action, details, created_at) VALUES (?, ?, ?, ?)",
            (admin_id, action, str(details)[:2000], iso_utc()),
        )

    async def get_admin_logs(self, limit: int = 15, offset: int = 0) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM admin_logs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))

    async def count_admin_logs(self) -> int:
        return int(await self.db.scalar("SELECT COUNT(*) FROM admin_logs", default=0))

    # ==================================================================
    # MAJBURIY OBUNA KANALLARI
    # ==================================================================
    async def add_required_channel(
        self, chat_id: str, title: str, username: str | None, invite_link: str | None, added_by: int
    ) -> int:
        now = iso_utc()
        chat_id = str(chat_id).strip()
        existing = await self.db.fetchone("SELECT id FROM required_channels WHERE chat_id = ?", (chat_id,))
        if existing:
            raise ValueError("Bu kanal allaqachon qo‘shilgan.")
        link = invite_link or (f"https://t.me/{username.lstrip('@')}" if username else None)
        return await self.db.execute(
            """
            INSERT INTO required_channels(chat_id, title, username, invite_link, enabled, added_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (chat_id, title, username, link, added_by, now, now),
        )

    async def update_required_channel(self, channel_id: int, **fields: Any) -> dict[str, Any] | None:
        allowed = {"title", "username", "invite_link", "enabled", "chat_id"}
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError("Noma’lum kanal maydoni.")
            if key == "enabled":
                value = 1 if parse_bool(value) else 0
            clean[key] = value
        if not clean:
            return await self.get_required_channel(channel_id)
        if "chat_id" in clean:
            clean["chat_id"] = str(clean["chat_id"]).strip()
            duplicate = await self.db.fetchone(
                "SELECT id FROM required_channels WHERE chat_id = ? AND id != ?",
                (clean["chat_id"], channel_id),
            )
            if duplicate:
                raise ValueError("Bu kanal allaqachon qo‘shilgan.")
        clean["updated_at"] = iso_utc()
        assignments = ", ".join(f"{col} = ?" for col in clean)
        await self.db.execute(
            f"UPDATE required_channels SET {assignments} WHERE id = ?", (*clean.values(), channel_id)
        )
        return await self.get_required_channel(channel_id)

    async def get_required_channel(self, channel_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM required_channels WHERE id = ?", (channel_id,))

    async def list_required_channels(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM required_channels"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id"
        return await self.db.fetchall(sql)

    async def delete_required_channel(self, channel_id: int) -> None:
        await self.db.execute("DELETE FROM required_channels WHERE id = ?", (channel_id,))

    async def toggle_required_channel(self, channel_id: int) -> bool:
        row = await self.get_required_channel(channel_id)
        if not row:
            raise ValueError("Kanal topilmadi.")
        new_value = 0 if int(row["enabled"]) else 1
        await self.update_required_channel(channel_id, enabled=new_value)
        return bool(new_value)

    async def get_user_subscriptions(self, user_id: int) -> dict[int, dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT s.channel_id, s.status, s.checked_at, s.joined_at, c.title, c.chat_id, c.username,
                   c.invite_link, c.enabled
            FROM subscriptions s JOIN required_channels c ON c.id = s.channel_id
            WHERE s.user_id = ? ORDER BY c.id
            """,
            (user_id,),
        )
        return {int(r["channel_id"]): r for r in rows}

    async def set_subscription_status(self, user_id: int, channel_id: int, status: str) -> None:
        if status not in ("subscribed", "pending", "error"):
            raise ValueError("Obuna holati noto‘g‘ri.")
        now = iso_utc()
        await self.db.execute(
            """
            INSERT INTO subscriptions(user_id, channel_id, status, checked_at, joined_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, channel_id) DO UPDATE SET
                status = excluded.status, checked_at = excluded.checked_at,
                joined_at = CASE WHEN excluded.status = 'subscribed'
                                 THEN COALESCE(subscriptions.joined_at, excluded.checked_at)
                                 ELSE subscriptions.joined_at END
            """,
            (user_id, channel_id, status, now, now if status == "subscribed" else None),
        )

    async def get_cached_subscription_ok(self, user_id: int, max_age_minutes: int = 5) -> bool:
        """Barcha yoqilgan kanallarga obuna yaqinda tasdiqlanganmi."""
        channels = await self.list_required_channels(enabled_only=True)
        if not channels:
            return True
        subs = await self.get_user_subscriptions(user_id)
        cutoff = now_utc() - timedelta(minutes=max_age_minutes)
        for channel in channels:
            sub = subs.get(int(channel["id"]))
            if not sub or sub["status"] != "subscribed":
                return False
            checked = parse_utc(sub.get("checked_at"))
            if not checked or checked < cutoff:
                return False
        return True

    # ==================================================================
    # YOG‘INGARCHILIK HODISALARI VA OGOHLANTIRISHLAR
    # ==================================================================
    async def find_matching_precip_event(
        self, city_key: str, event_type: str, start: datetime, tolerance_minutes: int = 90
    ) -> dict[str, Any] | None:
        rows = await self.db.fetchall(
            "SELECT * FROM precipitation_events WHERE city_key = ? AND event_type = ? AND active = 1 ORDER BY start_time",
            (city_key, event_type),
        )
        best: dict[str, Any] | None = None
        best_diff = float("inf")
        for row in rows:
            # Saqlangan vaqt mintaqa siljishi bilan saqlanadi (isoformat); uni
            # qayta mintaqalash noto‘g‘ri bo‘lardi — to‘g‘ridan-to‘g‘ri o‘qiymiz.
            try:
                stored_start = datetime.fromisoformat(str(row["start_time"]).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if stored_start.tzinfo is None:
                stored_start = stored_start.replace(tzinfo=start.tzinfo)
            elif start.tzinfo is None:
                stored_start = stored_start.replace(tzinfo=None)
            diff = abs((stored_start - start).total_seconds()) / 60.0
            if diff <= tolerance_minutes and diff < best_diff:
                best, best_diff = row, diff
        return best

    async def upsert_precipitation_event(
        self, event: dict[str, Any], checked_at: datetime | None = None, tolerance_minutes: int = 90
    ) -> tuple[int, dict[str, Any] | None]:
        """Hodisani saqlaydi. (event_id, oldingi_yozuv yoki None) qaytaradi."""
        city_key = event["city_key"]
        event_type = event["event_type"]
        start: datetime = event["start"]
        end: datetime = event["end"]
        now_utc = iso_utc(checked_at)
        now_iso = iso_utc()
        existing = await self.find_matching_precip_event(city_key, event_type, start, tolerance_minutes)
        metadata = json.dumps(event.get("metadata") or {}, ensure_ascii=False)
        if existing:
            await self.db.execute(
                """
                UPDATE precipitation_events SET
                    latitude = ?, longitude = ?, start_time = ?, end_time = ?, probability = ?,
                    expected_amount = ?, amount_unit = ?, last_checked_at = ?, active = 1,
                    metadata = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    float(event["latitude"]), float(event["longitude"]), start.isoformat(), end.isoformat(),
                    int(event.get("probability") or 0), float(event.get("expected_amount") or 0.0),
                    event.get("amount_unit") or "mm", now_utc, metadata, now_iso, existing["id"],
                ),
            )
            return int(existing["id"]), existing
        new_id = await self.db.execute(
            """
            INSERT INTO precipitation_events(
                city_key, latitude, longitude, event_type, start_time, end_time, probability,
                expected_amount, amount_unit, last_checked_at, active, metadata, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                city_key, float(event["latitude"]), float(event["longitude"]), event_type,
                start.isoformat(), end.isoformat(), int(event.get("probability") or 0),
                float(event.get("expected_amount") or 0.0), event.get("amount_unit") or "mm",
                now_utc, metadata, now_iso, now_iso,
            ),
        )
        return int(new_id), None

    async def deactivate_missing_precip_events(self, city_key: str, keep_ids: Sequence[int]) -> int:
        rows = await self.db.fetchall(
            "SELECT id FROM precipitation_events WHERE city_key = ? AND active = 1", (city_key,)
        )
        keep = {int(i) for i in keep_ids}
        count = 0
        for row in rows:
            if int(row["id"]) not in keep:
                await self.db.execute(
                    "UPDATE precipitation_events SET active = 0, updated_at = ? WHERE id = ?",
                    (iso_utc(), int(row["id"])),
                )
                count += 1
        return count

    async def has_precip_notification(self, event_id: int, user_id: int, stage: str) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 AS x FROM precipitation_alert_log WHERE event_id = ? AND user_id = ? AND stage = ? LIMIT 1",
            (event_id, user_id, stage),
        )
        return row is not None

    async def log_precip_notification(self, event_id: int, user_id: int, stage: str, fingerprint: str | None = None) -> None:
        await self.db.execute(
            "INSERT INTO precipitation_alert_log(event_id, user_id, stage, fingerprint, sent_at) VALUES (?, ?, ?, ?, ?)",
            (event_id, user_id, stage, fingerprint, iso_utc()),
        )

    async def get_precip_notification_stages(self, event_id: int, user_id: int) -> set[str]:
        rows = await self.db.fetchall(
            "SELECT DISTINCT stage FROM precipitation_alert_log WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        )
        return {str(row["stage"]) for row in rows}

    async def last_precip_notification_at(self, event_id: int, user_id: int) -> str | None:
        return await self.db.scalar(
            "SELECT sent_at FROM precipitation_alert_log WHERE event_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
            (event_id, user_id),
        )

    async def has_precip_notification_fingerprint(self, event_id: int, user_id: int, fingerprint: str) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 AS x FROM precipitation_alert_log WHERE event_id = ? AND user_id = ? AND fingerprint = ? LIMIT 1",
            (event_id, user_id, fingerprint),
        )
        return row is not None

    async def get_active_precip_events(self, city_key: str | None = None) -> list[dict[str, Any]]:
        if city_key:
            return await self.db.fetchall(
                "SELECT * FROM precipitation_events WHERE city_key = ? AND active = 1 ORDER BY start_time", (city_key,)
            )
        return await self.db.fetchall("SELECT * FROM precipitation_events WHERE active = 1 ORDER BY start_time")

    async def was_weather_alert_sent(self, user_id: int, alert_type: str, event_key: str) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 AS x FROM weather_alerts WHERE user_id = ? AND alert_type = ? AND event_key = ? LIMIT 1",
            (user_id, alert_type, event_key),
        )
        return row is not None

    async def log_weather_alert(
        self,
        user_id: int,
        city_key: str,
        alert_type: str,
        event_key: str,
        stage: str = "now",
        severity: str | None = None,
        title: str | None = None,
        message: str | None = None,
        expires_at: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self.db.execute(
            """
            INSERT INTO weather_alerts(user_id, city_key, alert_type, event_key, stage, severity, title, message,
                                       sent_at, expires_at, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, city_key, alert_type, event_key, stage, severity, title, message, iso_utc(),
                expires_at, json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )

    # ==================================================================
    # KUNLIK / KECHKI HISOBOTLAR
    # ==================================================================
    def _report_table(self, kind: str) -> str:
        if kind == "daily":
            return "daily_reports"
        if kind == "evening":
            return "evening_reports"
        raise ValueError("Hisobot turi noto‘g‘ri.")

    async def claim_report(self, kind: str, user_id: int, report_date: str, retry_after_minutes: int = 10) -> bool:
        """Hisobotni yuborish huquqini atomar oladi (takror yuborishning oldini oladi)."""
        table = self._report_table(kind)
        now = now_utc()
        now_s = iso_utc(now)
        async with self.db.transaction() as conn:
            cursor = await conn.execute(f"SELECT * FROM {table} WHERE user_id = ? AND report_date = ?", (user_id, report_date))
            row = await cursor.fetchone()
            await cursor.close()
            if row is None:
                await conn.execute(
                    f"INSERT INTO {table}(user_id, report_date, status, attempts, last_attempt_at) VALUES (?, ?, 'sending', 1, ?)",
                    (user_id, report_date, now_s),
                )
                return True
            row = dict(row)
            status = row.get("status")
            attempts = int(row.get("attempts") or 0)
            if status == "sent":
                return False
            if attempts >= 3:
                return False
            last_attempt = parse_utc(row.get("last_attempt_at") or row.get("sent_at"))
            if last_attempt and status in ("sending", "failed"):
                if now - last_attempt < timedelta(minutes=retry_after_minutes):
                    return False
            await conn.execute(
                f"UPDATE {table} SET status = 'sending', attempts = ?, last_attempt_at = ? WHERE user_id = ? AND report_date = ?",
                (attempts + 1, now_s, user_id, report_date),
            )
            return True

    async def finish_report(self, kind: str, user_id: int, report_date: str, success: bool) -> None:
        table = self._report_table(kind)
        if success:
            await self.db.execute(
                f"UPDATE {table} SET status = 'sent', sent_at = ? WHERE user_id = ? AND report_date = ?",
                (iso_utc(), user_id, report_date),
            )
        else:
            await self.db.execute(
                f"UPDATE {table} SET status = 'failed' WHERE user_id = ? AND report_date = ?",
                (user_id, report_date),
            )

    # ==================================================================
    # OMMAVIY XABARLAR
    # ==================================================================
    async def create_broadcast(
        self, admin_id: int, content_type: str, text: str | None, media_file_id: str | None,
        buttons: list[list[dict[str, str]]] | None,
    ) -> int:
        return await self.db.execute(
            """
            INSERT INTO broadcasts(admin_id, content_type, text, media_file_id, buttons, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (admin_id, content_type, text, media_file_id, json.dumps(buttons or [], ensure_ascii=False), iso_utc()),
        )

    async def get_broadcast(self, broadcast_id: int) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM broadcasts WHERE id = ?", (broadcast_id,))
        if row:
            row["buttons"] = _json_loads(row.get("buttons"), [])
        return row

    async def update_broadcast_status(
        self, broadcast_id: int, status: str, sent_count: int = 0, failed_count: int = 0, completed: bool = False
    ) -> None:
        await self.db.execute(
            """
            UPDATE broadcasts SET status = ?, sent_count = ?, failed_count = ?,
                completed_at = CASE WHEN ? = 1 THEN ? ELSE completed_at END
            WHERE id = ?
            """,
            (status, sent_count, failed_count, 1 if completed else 0, iso_utc(), broadcast_id),
        )

    # ==================================================================
    # YANGILIKLAR
    # ==================================================================
    async def list_news_sources(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM news_sources"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY category, id"
        return await self.db.fetchall(sql)

    async def get_news_source(self, source_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM news_sources WHERE id = ?", (source_id,))

    async def add_news_source(self, name: str, url: str, category: str, language: str = "en") -> int:
        now = iso_utc()
        try:
            return await self.db.execute(
                """
                INSERT INTO news_sources(name, url, category, language, enabled, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (name.strip()[:100], url.strip(), category, language.strip().lower()[:5] or "en", now, now),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Bu RSS manbasi allaqachon mavjud.") from exc
            raise

    async def update_news_source(self, source_id: int, **fields: Any) -> None:
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in NEWS_SOURCE_COLUMNS:
                raise ValueError("Noma’lum RSS maydoni.")
            if key == "enabled":
                value = 1 if parse_bool(value) else 0
            clean[key] = value
        if not clean:
            return
        clean["updated_at"] = iso_utc()
        assignments = ", ".join(f"{col} = ?" for col in clean)
        await self.db.execute(f"UPDATE news_sources SET {assignments} WHERE id = ?", (*clean.values(), source_id))

    async def delete_news_source(self, source_id: int) -> None:
        await self.db.execute("DELETE FROM news_sources WHERE id = ?", (source_id,))

    async def news_item_exists(self, guid: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM news_items WHERE guid = ?", (guid,))

    async def insert_news_item(
        self, source_id: int, guid: str, title: str, summary: str, link: str | None,
        published_at: str | None, category: str, language: str,
    ) -> tuple[int, bool]:
        existing = await self.news_item_exists(guid)
        if existing:
            return int(existing["id"]), False
        now = iso_utc()
        new_id = await self.db.execute(
            """
            INSERT INTO news_items(source_id, guid, title, summary, link, published_at, category, language,
                                   fetched_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (source_id, guid, title, summary, link, published_at, category, language, now, now),
        )
        return int(new_id), True

    async def update_news_translation(self, news_id: int, title: str, summary: str, language: str = "uz") -> None:
        await self.db.execute(
            "UPDATE news_items SET translated_title = ?, translated_summary = ?, translated_lang = ? WHERE id = ?",
            (title, summary, language, news_id),
        )

    async def get_news_item(self, news_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone(
            """
            SELECT n.*, s.name AS source_name, s.language AS source_language
            FROM news_items n LEFT JOIN news_sources s ON s.id = n.source_id
            WHERE n.id = ?
            """,
            (news_id,),
        )

    async def get_untranslated_news(self, limit: int = 20) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            """
            SELECT n.*, s.name AS source_name, s.language AS source_language
            FROM news_items n LEFT JOIN news_sources s ON s.id = n.source_id
            WHERE COALESCE(n.language, s.language, 'en') != 'uz' AND n.translated_title IS NULL
            ORDER BY n.id DESC LIMIT ?
            """,
            (limit,),
        )

    async def count_news_items(self) -> int:
        return int(await self.db.scalar("SELECT COUNT(*) FROM news_items", default=0))

    async def get_news_items(self, category: str | None = None, limit: int = 5, offset: int = 0) -> list[dict[str, Any]]:
        sql = """
            SELECT n.*, s.name AS source_name, s.language AS source_language
            FROM news_items n LEFT JOIN news_sources s ON s.id = n.source_id
        """
        params: list[Any] = []
        if category:
            sql += " WHERE n.category = ?"
            params.append(category)
        sql += " ORDER BY COALESCE(n.published_at, n.fetched_at) DESC, n.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return await self.db.fetchall(sql, tuple(params))

    async def is_news_delivered(self, news_id: int, user_id: int) -> bool:
        row = await self.db.fetchone("SELECT 1 AS x FROM news_deliveries WHERE news_id = ? AND user_id = ?", (news_id, user_id))
        return row is not None

    async def mark_news_delivered(self, news_id: int, user_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO news_deliveries(news_id, user_id, sent_at) VALUES (?, ?, ?)",
            (news_id, user_id, iso_utc()),
        )

    # ==================================================================
    # AI SOZLAMALARI VA FOYDALANISH
    # ==================================================================
    async def get_ai_settings(self) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM ai_settings WHERE id = 1")
        if row is None:
            await self.seed_defaults()
            row = await self.db.fetchone("SELECT * FROM ai_settings WHERE id = 1")
        return row or {
            "id": 1, "enabled": 1, "provider": "openai", "base_url": "https://api.openai.com/v1",
            "model": "gemini-2.5-flash", "system_prompt": AI_DEFAULT_SYSTEM_PROMPT,
            "max_requests_per_day": AI_DEFAULT_MAX_REQUESTS_PER_DAY, "temperature": 0.3,
        }

    async def update_ai_settings(self, updated_by: int | None = None, **fields: Any) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in AI_SETTING_COLUMNS:
                raise ValueError("Noma’lum AI sozlamasi.")
            if key == "enabled":
                clean[key] = 1 if parse_bool(value) else 0
            elif key == "max_requests_per_day":
                number = int(value)
                if not (1 <= number <= 10000):
                    raise ValueError("Kunlik limit 1 dan 10000 gacha bo‘lishi kerak.")
                clean[key] = number
            elif key == "temperature":
                number = float(str(value).replace(",", "."))
                if not (0.0 <= number <= 2.0):
                    raise ValueError("Temperature 0 va 2 orasida bo‘lishi kerak.")
                clean[key] = number
            elif key == "system_prompt":
                text = str(value).strip()
                if len(text) < 10:
                    raise ValueError("AI ko‘rsatmasi juda qisqa.")
                clean[key] = text[:4000]
            elif key == "base_url":
                text = str(value).strip().rstrip("/")
                if not text.startswith(("http://", "https://")):
                    raise ValueError("Base URL http:// yoki https:// bilan boshlanishi kerak.")
                clean[key] = text
            elif key == "model":
                text = str(value).strip()
                if not text:
                    raise ValueError("Model nomi bo‘sh bo‘lishi mumkin emas.")
                clean[key] = text[:120]
            elif key == "provider":
                text = str(value).strip().lower()[:40]
                if not text:
                    raise ValueError("Provayder nomi bo‘sh bo‘lishi mumkin emas.")
                clean[key] = text
        if not clean:
            return await self.get_ai_settings()
        clean["updated_at"] = iso_utc()
        clean["updated_by"] = updated_by
        assignments = ", ".join(f"{col} = ?" for col in clean)
        await self.db.execute(f"UPDATE ai_settings SET {assignments} WHERE id = 1", (*clean.values(),))
        return await self.get_ai_settings()

    async def get_ai_usage(self, user_id: int, usage_date: str | None = None) -> int:
        usage_date = usage_date or now_utc().date().isoformat()
        return int(await self.db.scalar(
            "SELECT count FROM ai_usage WHERE user_id = ? AND usage_date = ?", (user_id, usage_date), 0
        ))

    async def increment_ai_usage(self, user_id: int, usage_date: str | None = None) -> int:
        usage_date = usage_date or now_utc().date().isoformat()
        await self.db.execute(
            """
            INSERT INTO ai_usage(user_id, usage_date, count) VALUES (?, ?, 1)
            ON CONFLICT(user_id, usage_date) DO UPDATE SET count = count + 1
            """,
            (user_id, usage_date),
        )
        return await self.get_ai_usage(user_id, usage_date)

    # ==================================================================
    # API LOGLARI
    # ==================================================================
    async def log_api(
        self,
        service: str,
        endpoint: str | None,
        method: str,
        status_code: int | None,
        success: bool,
        duration_ms: int,
        error: str | None = None,
    ) -> None:
        try:
            await self.db.execute(
                """
                INSERT INTO api_logs(service, endpoint, method, status_code, success, duration_ms, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (service, (endpoint or "")[:500], method.upper(), status_code, 1 if success else 0,
                 int(duration_ms), (error or "")[:300] or None, iso_utc()),
            )
        except Exception as exc:  # loglash biznes-jarayonni to‘xtatmasligi kerak
            logger.warning("API logini yozib bo‘lmadi: %s", exc)

    async def get_api_summary(self, hours: int = 24) -> dict[str, dict[str, Any]]:
        cutoff = iso_utc(now_utc() - timedelta(hours=hours))
        rows = await self.db.fetchall(
            """
            SELECT service, COUNT(*) AS total, SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS errors,
                   AVG(duration_ms) AS avg_ms, MAX(CASE WHEN success = 1 THEN created_at END) AS last_success,
                   MAX(CASE WHEN success = 0 THEN created_at END) AS last_error,
                   MAX(CASE WHEN success = 0 THEN error END) AS last_error_text
            FROM api_logs WHERE created_at >= ? GROUP BY service
            """,
            (cutoff,),
        )
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            last_success = row.get("last_success")
            last_error = row.get("last_error")
            # Eng so‘nggi muvaffaqiyatli/xato yozuvini aniqlash
            latest_success = await self.db.fetchone(
                "SELECT created_at, status_code, duration_ms FROM api_logs WHERE service = ? AND success = 1 ORDER BY id DESC LIMIT 1",
                (row["service"],),
            )
            latest_error = await self.db.fetchone(
                "SELECT created_at, status_code, error FROM api_logs WHERE service = ? AND success = 0 ORDER BY id DESC LIMIT 1",
                (row["service"],),
            )
            result[row["service"]] = {
                "total": int(row.get("total") or 0),
                "errors": int(row.get("errors") or 0),
                "avg_ms": int(round(float(row.get("avg_ms") or 0))),
                "last_success": (latest_success or {}).get("created_at") or last_success,
                "last_success_status": (latest_success or {}).get("status_code"),
                "last_error": (latest_error or {}).get("created_at") or last_error,
                "last_error_status": (latest_error or {}).get("status_code"),
                "last_error_text": (latest_error or {}).get("error"),
            }
        return result

    async def get_recent_api_errors(self, limit: int = 5) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM api_logs WHERE success = 0 ORDER BY id DESC LIMIT ?", (limit,))

    async def get_system_counts(self) -> dict[str, int]:
        return await self.db.table_counts()
