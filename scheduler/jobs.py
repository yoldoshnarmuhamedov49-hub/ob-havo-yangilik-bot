"""Rejalashtirilgan vazifalar: ob-havo monitoringi, hisobotlar, yangiliklar, tozalash.

Barcha vazifalar sinovdan o‘tkazish uchun alohida funksiyalarga ajratilgan.
Muhim qoidalar:
- API xatosi yoki eskirgan kesh (stale) bo‘lsa ogohlantirish yuborilmaydi.
- Bir xil hodisa/bosqich uchun takroriy ogohlantirish yuborilmaydi.
- Har bir foydalanuvchining shaxsiy sozlamalari va vaqt mintaqasi hisobga olinadi.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from config import Settings
from database.db import Database
from database.repository import Repository
from services.air_quality_service import AirQualityService
from services.alert_service import AlertService
from services.api_client import ApiError
from services.bundle import load_weather_bundle
from services.news_service import NewsService
from services.weather_service import WeatherService
from utils.constants import parse_bool
from utils.time_utils import get_zone, now_utc
from utils.weather_text import format_daily_report, format_evening_report

logger = logging.getLogger(__name__)

# Xavfli hodisalar uchun global (admin panelidagi) yoqish/o‘chirish sozlamalari.
# temp_change uchun alohida global sozlama yo‘q — foydalanuvchi sozlamalariga bo‘ysunadi.
HAZARD_GLOBAL_FLAG: dict[str, str] = {
    "thunderstorm": "thunderstorm_alert_enabled",
    "wind": "wind_alert_enabled",
    "fog": "fog_alert_enabled",
    "freeze": "freeze_alert_enabled",
    "heat": "heat_alert_enabled",
    "cold": "cold_alert_enabled",
}

REPORT_KINDS: tuple[str, ...] = ("daily", "evening")
REPORT_DEFAULTS: dict[str, str] = {"daily": "07:00", "evening": "20:00"}
# Kunlik/kechki hisobot belgilangan vaqtdan keyin qancha vaqtgacha yuborilishi mumkin.
REPORT_MAX_LATE_MINUTES = 180
AUTO_BACKUP_KEEP = 7


def city_key_for(latitude: float, longitude: float) -> str:
    """Bir xil shahar uchun barqaror kalit (2 xona aniqlikda yaxlitlanadi)."""
    return f"{float(latitude):.2f},{float(longitude):.2f}"


def group_targets_by_city(targets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Foydalanuvchilarni shahar (koordinata) guruhlariga ajratadi."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for target in targets:
        try:
            key = city_key_for(float(target["latitude"]), float(target["longitude"]))
        except (KeyError, TypeError, ValueError):
            continue
        groups.setdefault(key, []).append(target)
    return groups


def parse_hhmm(value: Any) -> tuple[int, int] | None:
    """'HH:MM' satrini (soat, daqiqa) ga aylantiradi; noto‘g‘ri bo‘lsa None."""
    parts = str(value or "").strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def hazard_globally_allowed(bot_settings: dict[str, Any], hazard_type: str) -> bool:
    flag = HAZARD_GLOBAL_FLAG.get(hazard_type)
    if not flag:
        return True
    return bool(parse_bool(bot_settings.get(flag, 1)))


class _StaleDataError(RuntimeError):
    """Rejalashtirilgan xabar uchun faqat eskirgan kesh mavjud bo‘lganda ishlatiladi."""


class SchedulerJobs:
    """Scheduler tomonidan chaqiriladigan asinxron vazifalar to‘plami."""

    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        db: Database,
        weather_service: WeatherService,
        air_service: AirQualityService,
        alert_service: AlertService,
        news_service: NewsService,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.db = db
        self.weather_service = weather_service
        self.air_service = air_service
        self.alert_service = alert_service
        self.news_service = news_service

    # ------------------------------------------------------------------
    # Monitoring
    # ------------------------------------------------------------------
    @staticmethod
    def _db_event(city_key: str, latitude: float, longitude: float, event: dict[str, Any]) -> dict[str, Any]:
        metadata = dict(event.get("metadata") or {})
        metadata.setdefault("kind", event.get("kind"))
        metadata.setdefault("label", event.get("label"))
        return {
            "city_key": city_key,
            "latitude": float(latitude),
            "longitude": float(longitude),
            "event_type": event["event_type"],
            "start": event["start"],
            "end": event["end"],
            "probability": int(event.get("probability") or 0),
            "expected_amount": float(event.get("expected_amount") or 0.0),
            "amount_unit": event.get("amount_unit") or "mm",
            "metadata": metadata,
        }

    async def run_monitor(self, now: datetime | None = None) -> dict[str, int]:
        """Barcha faol shaharlarni tekshiradi va kerakli ogohlantirishlarni yuboradi."""
        now_dt = now or now_utc()
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        now_dt = now_dt.astimezone(timezone.utc)

        summary: dict[str, int] = {
            "groups": 0, "events": 0, "alerts": 0, "hazards": 0, "air": 0, "skipped": 0, "failed": 0,
        }
        bot_settings = await self.repo.get_bot_settings()
        thresholds = dict(bot_settings)
        lead_times = [int(x) for x in (bot_settings.get("lead_times_minutes") or [180, 120, 60, 0])]
        air_enabled = bool(parse_bool(bot_settings.get("air_quality_alert_enabled", 1)))
        air_threshold = int(bot_settings.get("air_quality_aqi_threshold") or 151)

        targets = await self.repo.get_monitor_targets()
        groups = group_targets_by_city(targets)
        summary["groups"] = len(groups)

        for city_key, city_targets in groups.items():
            first = city_targets[0]
            try:
                latitude = float(first["latitude"])
                longitude = float(first["longitude"])
            except (KeyError, TypeError, ValueError):
                continue

            try:
                bundle = await load_weather_bundle(
                    self.weather_service,
                    self.air_service,
                    latitude,
                    longitude,
                    bot_settings,
                    now=now_dt,
                    need_air=air_enabled,
                    need_marine=False,
                )
            except ApiError as exc:
                summary["failed"] += 1
                logger.warning("Monitoring: %s uchun prognoz API xatosi (%s)", city_key, type(exc).__name__)
                continue
            except Exception as exc:  # pragma: no cover - himoya
                summary["failed"] += 1
                logger.error("Monitoring: %s uchun kutilmagan xato (%s)", city_key, type(exc).__name__)
                continue

            if bundle.get("stale"):
                summary["skipped"] += 1
                logger.info("Monitoring: %s uchun eskirgan kesh ishlatildi, ogohlantirishlar o‘tkazildi", city_key)
                continue

            event_rows: list[tuple[int, dict[str, Any], dict[str, Any] | None]] = []
            keep_ids: list[int] = []
            for event in bundle.get("events") or []:
                db_event = self._db_event(city_key, latitude, longitude, event)
                try:
                    event_id, old_row = await self.repo.upsert_precipitation_event(db_event, checked_at=now_dt)
                except Exception as exc:  # pragma: no cover - himoya
                    logger.warning("Monitoring: hodisani saqlashda xato (%s)", type(exc).__name__)
                    continue
                keep_ids.append(event_id)
                event_rows.append((event_id, event, old_row))
            try:
                await self.repo.deactivate_missing_precip_events(city_key, keep_ids)
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Monitoring: eski hodisalarni yopishda xato (%s)", type(exc).__name__)
            summary["events"] += len(event_rows)

            for target in city_targets:
                try:
                    await self._notify_target(
                        target=target,
                        city_key=city_key,
                        bundle=bundle,
                        event_rows=event_rows,
                        bot_settings=bot_settings,
                        thresholds=thresholds,
                        lead_times=lead_times,
                        air_threshold=air_threshold,
                        air_enabled=air_enabled,
                        now_dt=now_dt,
                        summary=summary,
                    )
                except Exception as exc:  # pragma: no cover - himoya
                    logger.warning(
                        "Monitoring: foydalanuvchi %s ga ogohlantirish yuborishda xato (%s)",
                        target.get("user_id"), type(exc).__name__,
                    )
        return summary

    async def _notify_target(
        self,
        *,
        target: dict[str, Any],
        city_key: str,
        bundle: dict[str, Any],
        event_rows: list[tuple[int, dict[str, Any], dict[str, Any] | None]],
        bot_settings: dict[str, Any],
        thresholds: dict[str, Any],
        lead_times: list[int],
        air_threshold: int,
        air_enabled: bool,
        now_dt: datetime,
        summary: dict[str, int],
    ) -> None:
        try:
            user_id = int(target["user_id"])
        except (KeyError, TypeError, ValueError):
            return
        user_settings = target.get("settings") or {}
        if not parse_bool(user_settings.get("notify_enabled", 1)):
            return
        city_name = str(target.get("city_name") or "Shahar")
        units = str(user_settings.get("units") or "metric")
        tz_name = target.get("timezone") or self.settings.default_timezone or "Asia/Tashkent"
        now_local = now_dt.astimezone(get_zone(tz_name))

        # 1. Yog‘ingarchilik hodisalari — bosqichli oldindan ogohlantirish
        for event_id, event, old_row in event_rows:
            try:
                if event["end"] <= now_local:
                    continue
                event_type = event.get("event_type") or "unknown"
                if not self.alert_service.qualifies(event, thresholds):
                    continue
                if not self.alert_service.global_allows(bot_settings, event_type):
                    continue
                if not self.alert_service.user_wants_event(user_settings, event_type):
                    continue

                sent_stages = await self.repo.get_precip_notification_stages(event_id, user_id)
                stage = self.alert_service.due_stage(event, now_local, lead_times, sent_stages)
                sent = False
                if stage is not None:
                    sent = await self.alert_service.send_precip_alert(
                        user_id=user_id,
                        city_name=city_name,
                        units=units,
                        event_id=event_id,
                        event=event,
                        stage=stage,
                        now_local=now_local,
                    )
                elif old_row is not None and sent_stages:
                    sent = await self.alert_service.maybe_send_precip_update(
                        user_id=user_id,
                        city_name=city_name,
                        units=units,
                        event_id=event_id,
                        event=event,
                        old_row=old_row,
                        sent_stages=sent_stages,
                        thresholds=thresholds,
                        now_local=now_local,
                    )
                if sent:
                    summary["alerts"] += 1
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning(
                    "Monitoring: yog‘in ogohlantirishida xato (user=%s, event=%s): %s",
                    user_id, event_id, type(exc).__name__,
                )

        # 2. Boshqa xavfli hodisalar (momaqaldiroq, shamol, tuman, muzlash, issiq, sovuq, harorat o‘zgarishi)
        for hazard in bundle.get("hazards") or []:
            try:
                if hazard["end"] <= now_local:
                    continue
                hazard_type = str(hazard.get("hazard_type") or "")
                if not hazard_globally_allowed(bot_settings, hazard_type):
                    continue
                sent = await self.alert_service.notify_hazard(
                    user_id=user_id,
                    city_key=city_key,
                    city_name=city_name,
                    units=units,
                    hazard=hazard,
                    user_settings=user_settings,
                    now_local=now_local,
                )
                if sent:
                    summary["hazards"] += 1
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning(
                    "Monitoring: xavfli hodisa ogohlantirishida xato (user=%s): %s",
                    user_id, type(exc).__name__,
                )

        # 3. Havo sifati ogohlantirishlari
        air = bundle.get("air")
        if air_enabled and isinstance(air, dict):
            try:
                sent = await self.alert_service.notify_air_quality(
                    user_id=user_id,
                    city_key=city_key,
                    city_name=city_name,
                    parsed_air=air,
                    user_settings=user_settings,
                    threshold=air_threshold,
                    now_local=now_local,
                )
                if sent:
                    summary["air"] += 1
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Monitoring: havo sifati ogohlantirishida xato (user=%s): %s", user_id, type(exc).__name__)

    # ------------------------------------------------------------------
    # Kunlik va kechki hisobotlar
    # ------------------------------------------------------------------
    async def send_due_reports(self, now: datetime | None = None) -> dict[str, int]:
        """Belgilangan vaqti kelgan kunlik/kechki hisobotlarni yuboradi."""
        now_dt = now or now_utc()
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        summary: dict[str, int] = {"daily": 0, "evening": 0, "failed": 0, "claimed": 0}
        bot_settings = await self.repo.get_bot_settings()
        bundle_cache: dict[tuple[float, float], dict[str, Any] | BaseException] = {}

        for kind in REPORT_KINDS:
            try:
                targets = await self.repo.get_report_targets(kind)
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Hisobot maqsadlarini olishda xato (%s): %s", kind, type(exc).__name__)
                continue
            for target in targets:
                try:
                    await self._process_report_target(
                        kind, target, now_dt, bot_settings, bundle_cache, summary
                    )
                except Exception as exc:  # pragma: no cover - himoya
                    logger.warning("Hisobot vazifasida kutilmagan xato (%s): %s", kind, type(exc).__name__)
        return summary

    async def _process_report_target(
        self,
        kind: str,
        target: dict[str, Any],
        now_dt: datetime,
        bot_settings: dict[str, Any],
        bundle_cache: dict[tuple[float, float], dict[str, Any] | BaseException],
        summary: dict[str, int],
    ) -> None:
        try:
            user_id = int(target["user_id"])
            latitude = float(target["latitude"])
            longitude = float(target["longitude"])
        except (KeyError, TypeError, ValueError):
            return

        tz_name = target.get("timezone") or self.settings.default_timezone or "Asia/Tashkent"
        local_now = now_dt.astimezone(get_zone(tz_name))
        raw_time = target.get("report_time") or target.get("daily_time" if kind == "daily" else "evening_time")
        parsed = parse_hhmm(raw_time if raw_time is not None else REPORT_DEFAULTS[kind]) or parse_hhmm(REPORT_DEFAULTS[kind])
        if parsed is None:
            return
        hour, minute = parsed
        scheduled = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if local_now < scheduled:
            return
        if (local_now - scheduled) > timedelta(minutes=REPORT_MAX_LATE_MINUTES):
            return

        report_date = local_now.date().isoformat()
        try:
            claimed = await self.repo.claim_report(kind, user_id, report_date)
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Hisobotni band qilishda xato (user=%s): %s", user_id, type(exc).__name__)
            return
        if not claimed:
            return
        summary["claimed"] += 1

        success = False
        try:
            cache_key = (round(latitude, 2), round(longitude, 2))
            if cache_key not in bundle_cache:
                try:
                    bundle_cache[cache_key] = await load_weather_bundle(
                        self.weather_service,
                        self.air_service,
                        latitude,
                        longitude,
                        bot_settings,
                        now=now_dt,
                        need_air=True,
                        need_marine=False,
                    )
                except ApiError as exc:
                    bundle_cache[cache_key] = exc
            cached = bundle_cache[cache_key]
            if isinstance(cached, BaseException):
                raise cached
            if cached.get("stale"):
                raise _StaleDataError("eskirgan kesh")

            forecast = cached["forecast"]
            city_name = str(target.get("city_name") or "Shahar")
            units = str(target.get("units") or "metric")
            if kind == "daily":
                text = format_daily_report(
                    forecast, city_name, units, cached.get("air"),
                    cached.get("events") or [], cached.get("hazards") or [], now=cached.get("now"),
                )
            else:
                text = format_evening_report(
                    forecast, city_name, units, cached.get("air"),
                    cached.get("events") or [], cached.get("hazards") or [], now=cached.get("now"),
                )
            success = bool(await self.alert_service.send_text(user_id, text))
        except ApiError as exc:
            logger.warning("Hisobot uchun prognoz API xatosi (%s, user=%s): %s", kind, user_id, type(exc).__name__)
        except _StaleDataError:
            logger.info("Hisobot uchun faqat eskirgan kesh mavjud (%s, user=%s), keyinroq qayta uriniladi", kind, user_id)
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Hisobot yuborishda xato (%s, user=%s): %s", kind, user_id, type(exc).__name__)
        finally:
            try:
                await self.repo.finish_report(kind, user_id, report_date, success)
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Hisobot holatini saqlashda xato (user=%s): %s", user_id, type(exc).__name__)

        if success:
            summary[kind] = summary.get(kind, 0) + 1
        else:
            summary["failed"] += 1

    # ------------------------------------------------------------------
    # Yangiliklar
    # ------------------------------------------------------------------
    async def run_news(self, deliver: bool = True) -> dict[str, Any]:
        if deliver:
            bot_settings = await self.repo.get_bot_settings()
            if not parse_bool(bot_settings.get("news_enabled", 1)):
                deliver = False
        return await self.news_service.fetch_all(deliver=deliver)

    # ------------------------------------------------------------------
    # Kesh tozalash va avtomatik zaxira nusxa
    # ------------------------------------------------------------------
    async def _prune_auto_backups(self) -> int:
        try:
            files = sorted(
                self.db.backup_dir.glob("auto_*.sqlite"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return 0
        removed = 0
        for path in files[AUTO_BACKUP_KEEP:]:
            try:
                path.unlink()
                removed += 1
            except OSError:
                logger.warning("Eski avtomatik zaxira nusxasini o‘chirib bo‘lmadi: %s", path.name)
        return removed

    async def run_cleanup(self) -> dict[str, Any]:
        result: dict[str, Any] = {"cache_purged": 0, "backup": None, "pruned": 0, "errors": []}
        try:
            result["cache_purged"] = int(await self.db.cache_purge_expired(keep_stale_hours=24))
        except Exception as exc:  # pragma: no cover - himoya
            result["errors"].append(f"cache:{type(exc).__name__}")
            logger.warning("Keshni tozalashda xato: %s", type(exc).__name__)
        try:
            path = await self.db.backup("auto")
            result["backup"] = path.name
            result["pruned"] = await self._prune_auto_backups()
        except Exception as exc:  # pragma: no cover - himoya
            result["errors"].append(f"backup:{type(exc).__name__}")
            logger.warning("Avtomatik zaxira nusxa yaratishda xato: %s", type(exc).__name__)
        return result
