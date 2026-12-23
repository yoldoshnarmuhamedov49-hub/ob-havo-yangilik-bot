"""Ogohlantirishlarni yuborish, takrorlarni cheklash va foydalanuvchi sozlamalarini hisobga olish."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup

from database.repository import Repository
from utils.constants import parse_bool
from utils.helpers import aqi_category
from utils.time_utils import format_short_date_uz, iso_utc, now_utc, parse_utc
from utils.weather_text import format_air_quality_alert, format_hazard_alert, format_precip_alert

logger = logging.getLogger(__name__)

PRECIP_USER_PREF = {
    "rain": "rain_alerts",
    "snow": "snow_alerts",
    "mixed": "mixed_alerts",
    "freezing_rain": "freeze_alerts",
}
PRECIP_GLOBAL_FLAG = {
    "rain": "rain_alert_enabled",
    "snow": "snow_alert_enabled",
    "mixed": "mixed_alert_enabled",
    "freezing_rain": "freeze_alert_enabled",
}
HAZARD_USER_PREF = {
    "thunderstorm": "thunderstorm_alerts",
    "wind": "wind_alerts",
    "fog": "fog_alerts",
    "freeze": "freeze_alerts",
    "heat": "heat_alerts",
    "cold": "cold_alerts",
    # temp_change uchun alohida sozlama yo‘q: umumiy bildirishnoma sozlamasiga bo‘ysunadi
}


def _retry_after_seconds(exc: TelegramRetryAfter) -> float:
    value = getattr(exc, "retry_after", 1)
    if isinstance(value, timedelta):
        return max(0.0, value.total_seconds())
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 1.0


def _is_blocked_error(exc: TelegramBadRequest) -> bool:
    text = str(exc).lower()
    return "chat not found" in text or "user is deactivated" in text or "bot was blocked" in text


class AlertService:
    def __init__(self, bot: Any, repo: Repository) -> None:
        self.bot = bot
        self.repo = repo

    # ------------------------------------------------------------------
    # Xabar yuborish
    # ------------------------------------------------------------------
    async def send_text(self, user_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> bool:
        """Xavfsiz xabar yuborish: bloklanganlarni belgilaydi, retry_after ni kutadi."""
        for attempt in range(2):
            try:
                await self.bot.send_message(
                    chat_id=user_id,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                return True
            except TelegramRetryAfter as exc:
                wait = min(_retry_after_seconds(exc), 60.0)
                logger.warning("Telegram flood limit: %s soniya kutiladi", wait)
                if attempt == 0:
                    await asyncio.sleep(wait)
                    continue
                return False
            except TelegramForbiddenError:
                await self.repo.set_user_blocked(user_id, True)
                logger.info("Foydalanuvchi %s botni bloklagan", user_id)
                return False
            except TelegramBadRequest as exc:
                if _is_blocked_error(exc):
                    await self.repo.set_user_blocked(user_id, True)
                logger.warning("Foydalanuvchi %s ga xabar yuborilmadi: %s", user_id, str(exc)[:150])
                return False
            except Exception as exc:  # tarmoq xatolari
                logger.warning("Xabar yuborishda xatolik (%s): %s", user_id, type(exc).__name__)
                if attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                return False
        return False

    # ------------------------------------------------------------------
    # YOG‘INGARCHILIK OGOHLANTIRISHLARI
    # ------------------------------------------------------------------
    @staticmethod
    def due_stage(
        event: dict[str, Any],
        now_local: datetime,
        lead_times: list[int],
        sent_stages: set[str],
    ) -> str | None:
        """Hodisa uchun qaysi bosqichda ogohlantirish yuborish kerakligini aniqlaydi.

        - Har bir bosqich (masalan, 180, 120, 60, 0 daqiqa) faqat bir marta yuboriladi.
        - Agar biror bosqich o‘tkazib yuborilgan bo‘lsa (hodisa keyin paydo bo‘lgan yoki
          monitoring kechikkan), undan keyin faqat undan kichikroq (yaqinroq) bosqichlar
          yuboriladi; eski bosqichlar orqaga qaytib yuborilmaydi.
        """
        start: datetime = event["start"]
        end: datetime = event["end"]
        if end <= now_local:
            return None
        minutes_until = (start - now_local).total_seconds() / 60.0
        normalized = sorted({max(0, int(x)) for x in lead_times}, reverse=True)
        numeric_sent: list[int] = []
        for value in sent_stages:
            try:
                numeric_sent.append(int(value))
            except (TypeError, ValueError):
                continue
        # Eng kichik yuborilgan bosqichdan katta yoki teng bosqichlar endi dolzarb emas.
        upper_bound = min(numeric_sent) if numeric_sent else None
        eligible: list[int] = []
        for stage in normalized:
            if str(stage) in sent_stages:
                continue
            if upper_bound is not None and stage >= upper_bound:
                continue
            threshold = 15 if stage == 0 else stage
            if minutes_until <= threshold:
                eligible.append(stage)
        if not eligible:
            return None
        # Eng yaqin (eng kichik) yetib kelgan bosqichni tanlaymiz.
        return str(min(eligible))

    def qualifies(self, event: dict[str, Any], thresholds: dict[str, Any]) -> bool:
        """Admin belgilagan ehtimol va miqdor chegaralariga mos keladimi."""
        event_type = event["event_type"]
        if event_type == "rain":
            prob_threshold = int(thresholds.get("rain_probability_threshold", 50))
            amount_threshold = float(thresholds.get("rain_amount_threshold", 0.1))
        elif event_type == "snow":
            prob_threshold = int(thresholds.get("snow_probability_threshold", 45))
            amount_threshold = float(thresholds.get("snow_amount_threshold", 0.1))
        elif event_type == "mixed":
            prob_threshold = min(
                int(thresholds.get("rain_probability_threshold", 50)),
                int(thresholds.get("snow_probability_threshold", 45)),
            )
            amount_threshold = min(
                float(thresholds.get("rain_amount_threshold", 0.1)),
                float(thresholds.get("snow_amount_threshold", 0.1)),
            )
        elif event_type == "freezing_rain":
            prob_threshold = int(thresholds.get("rain_probability_threshold", 50))
            amount_threshold = float(thresholds.get("rain_amount_threshold", 0.1))
        else:
            return False
        probability = int(event.get("probability") or 0)
        amount = float(event.get("expected_amount") or 0.0)
        return probability >= prob_threshold and amount >= amount_threshold

    @staticmethod
    def global_allows(global_settings: dict[str, Any], event_type: str) -> bool:
        flag = PRECIP_GLOBAL_FLAG.get(event_type)
        if not flag:
            return False
        return bool(parse_bool(global_settings.get(flag, 1)))

    @staticmethod
    def user_wants_event(user_settings: dict[str, Any], event_type: str) -> bool:
        pref = PRECIP_USER_PREF.get(event_type)
        if not pref:
            return False
        if not parse_bool(user_settings.get("notify_enabled", 1)):
            return False
        return bool(parse_bool(user_settings.get(pref, 1)))

    @staticmethod
    def significant_change(old_row: dict[str, Any] | None, new_event: dict[str, Any], thresholds: dict[str, Any]) -> bool:
        """Prognoz oldingi saqlangan holatga nisbatan sezilarli o‘zgarganmi."""
        if old_row is None:
            return False
        old_start = parse_utc(old_row.get("start_time"))
        old_end = parse_utc(old_row.get("end_time"))
        if old_start is None or old_end is None:
            return False
        new_start: datetime = new_event["start"]
        new_end: datetime = new_event["end"]
        # Vaqt mintaqalari farq qilsa ham to‘g‘ri taqqoslash uchun UTC ga o‘tkazamiz
        if old_start.tzinfo is None:
            old_start = old_start.replace(tzinfo=new_start.tzinfo)
        if old_end.tzinfo is None:
            old_end = old_end.replace(tzinfo=new_end.tzinfo)
        start_diff = abs((old_start.astimezone(new_start.tzinfo) - new_start).total_seconds()) / 60.0
        end_diff = abs((old_end.astimezone(new_end.tzinfo) - new_end).total_seconds()) / 60.0
        if start_diff >= float(thresholds.get("update_significant_minutes", 30)):
            return True
        if end_diff >= float(thresholds.get("update_significant_minutes", 30)):
            return True
        old_amount = float(old_row.get("expected_amount") or 0.0)
        new_amount = float(new_event.get("expected_amount") or 0.0)
        if abs(old_amount - new_amount) >= float(thresholds.get("update_significant_amount", 1.0)):
            return True
        old_prob = int(old_row.get("probability") or 0)
        new_prob = int(new_event.get("probability") or 0)
        if abs(old_prob - new_prob) >= int(thresholds.get("update_significant_probability", 25)):
            return True
        try:
            import json

            old_meta = json.loads(old_row.get("metadata") or "{}")
        except (TypeError, ValueError):
            old_meta = {}
        if old_meta.get("kind") and new_event.get("kind") and old_meta.get("kind") != new_event.get("kind"):
            return True
        return False

    async def send_precip_alert(
        self,
        user_id: int,
        city_name: str,
        units: str,
        event_id: int,
        event: dict[str, Any],
        stage: str,
        now_local: datetime,
        updated: bool = False,
    ) -> bool:
        text = format_precip_alert(event, city_name, units, stage=stage, updated=updated, now=now_local)
        sent = await self.send_text(user_id, text)
        if sent:
            if updated or stage == "update":
                fingerprint = self._event_fingerprint(event)
                await self.repo.log_precip_notification(event_id, user_id, "update", fingerprint)
            else:
                await self.repo.log_precip_notification(event_id, user_id, stage, self._event_fingerprint(event))
        return sent

    @staticmethod
    def _event_fingerprint(event: dict[str, Any]) -> str:
        return (
            f"{event['start'].strftime('%Y%m%d%H%M')}:{event['end'].strftime('%Y%m%d%H%M')}:"
            f"{round(float(event.get('expected_amount') or 0.0), 1)}:{int(event.get('probability') or 0)}:{event.get('kind')}"
        )

    async def maybe_send_precip_update(
        self,
        user_id: int,
        city_name: str,
        units: str,
        event_id: int,
        event: dict[str, Any],
        old_row: dict[str, Any] | None,
        sent_stages: set[str],
        thresholds: dict[str, Any],
        now_local: datetime,
    ) -> bool:
        """Hodisa vaqti/miqdori sezilarli o‘zgargan bo‘lsa yangilangan xabar yuboradi."""
        if old_row is None or not sent_stages:
            return False
        if not self.significant_change(old_row, event, thresholds):
            return False
        last_at = await self.repo.last_precip_notification_at(event_id, user_id)
        last_dt = parse_utc(last_at)
        now_utc = now_local.astimezone(timezone.utc)
        cooldown = int(thresholds.get("repeat_cooldown_minutes", 90))
        if last_dt is not None and (now_utc - last_dt) < timedelta(minutes=cooldown):
            return False
        fingerprint = self._event_fingerprint(event)
        if await self.repo.has_precip_notification_fingerprint(event_id, user_id, fingerprint):
            return False
        return await self.send_precip_alert(user_id, city_name, units, event_id, event, "update", now_local, updated=True)

    # ------------------------------------------------------------------
    # BOSHQA XAVFLI HODISALAR
    # ------------------------------------------------------------------
    @staticmethod
    def user_wants_hazard(user_settings: dict[str, Any], hazard_type: str) -> bool:
        if not parse_bool(user_settings.get("notify_enabled", 1)):
            return False
        pref = HAZARD_USER_PREF.get(hazard_type)
        if not pref:
            return True
        return bool(parse_bool(user_settings.get(pref, 1)))

    async def notify_hazard(
        self,
        user_id: int,
        city_key: str,
        city_name: str,
        units: str,
        hazard: dict[str, Any],
        user_settings: dict[str, Any],
        now_local: datetime,
    ) -> bool:
        if not self.user_wants_hazard(user_settings, hazard["hazard_type"]):
            return False
        if await self.repo.was_weather_alert_sent(user_id, hazard["hazard_type"], hazard["event_key"]):
            return False
        text = format_hazard_alert(hazard, city_name, units, now=now_local)
        sent = await self.send_text(user_id, text)
        if sent:
            await self.repo.log_weather_alert(
                user_id=user_id,
                city_key=city_key,
                alert_type=hazard["hazard_type"],
                event_key=hazard["event_key"],
                stage="now",
                severity=hazard.get("severity"),
                title=hazard.get("label"),
                message=text,
                expires_at=iso_utc(hazard["end"]),
                metadata=hazard.get("details") or {},
            )
        return sent

    async def notify_air_quality(
        self,
        user_id: int,
        city_key: str,
        city_name: str,
        parsed_air: dict[str, Any],
        user_settings: dict[str, Any],
        threshold: int,
        now_local: datetime,
    ) -> bool:
        if not parse_bool(user_settings.get("notify_enabled", 1)):
            return False
        if not parse_bool(user_settings.get("air_quality_alerts", 1)):
            return False
        aqi = parsed_air.get("aqi")
        cat = aqi_category(aqi)
        if cat is None or int(cat["value"]) < int(threshold):
            return False
        level = int(cat["value"]) // 50
        event_key = f"air:{now_local.date().isoformat()}:{level}"
        if await self.repo.was_weather_alert_sent(user_id, "air_quality", event_key):
            return False
        text = format_air_quality_alert(parsed_air, city_name, int(threshold))
        sent = await self.send_text(user_id, text)
        if sent:
            await self.repo.log_weather_alert(
                user_id=user_id,
                city_key=city_key,
                alert_type="air_quality",
                event_key=event_key,
                stage="now",
                severity="high" if int(cat["value"]) > 200 else "moderate",
                title=f"Havo sifati: {cat['label']}",
                message=text,
                expires_at=iso_utc(now_local + timedelta(hours=12)),
                metadata={"aqi": cat["value"], "category": cat["label"]},
            )
        return sent
