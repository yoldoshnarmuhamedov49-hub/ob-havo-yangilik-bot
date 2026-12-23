"""Ogohlantirish xizmati testlari: bosqichlar, filtrlar, takrorlarni cheklash, yangilanishlar."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage

from scheduler.jobs import SchedulerJobs
from services.air_quality_service import AirQualityService
from services.alert_service import AlertService
from services.precipitation_service import build_precipitation_events, detect_hazards
from tests.conftest import (
    OTHER_USER_ID,
    USER_ID,
    add_user_with_location,
    local_dt,
    make_air_raw,
    make_forecast,
    make_rain_hour,
    make_snow_hour,
    to_utc,
)
from utils.time_utils import iso_utc

NOW = local_dt(2026, 6, 15, 12, 0)
LEADS = [180, 120, 60, 0]
LAT = 41.31
LON = 69.24
CITY_KEY = "41.31,69.24"
THRESHOLDS = {
    "rain_probability_threshold": 50,
    "rain_amount_threshold": 0.1,
    "snow_probability_threshold": 45,
    "snow_amount_threshold": 0.1,
    "update_significant_minutes": 30,
    "update_significant_amount": 1.0,
    "update_significant_probability": 25,
    "repeat_cooldown_minutes": 90,
}


def event(start_hour: int, end_hour: int | None = None, *, day: int = 15) -> dict:
    start = local_dt(2026, 6, day, start_hour)
    end = local_dt(2026, 6, day, end_hour if end_hour is not None else start_hour + 1)
    return {"start": start, "end": end}


def db_event(ev: dict, city_key: str = CITY_KEY) -> dict:
    return SchedulerJobs._db_event(city_key, LAT, LON, ev)


def sample_events() -> list[dict]:
    forecast = make_forecast(
        NOW, days=2,
        hour_overrides={
            14: make_rain_hour(rain_mm=1.0, probability=80),
            15: make_rain_hour(rain_mm=0.6, probability=80),
            20: make_snow_hour(snow_cm=0.8, probability=70),
        },
    )
    return build_precipitation_events(forecast, now=to_utc(NOW))


# ===========================================================================
# due_stage — bosqichlarni tanlash
# ===========================================================================
def test_due_stage_selects_reached_stage():
    assert AlertService.due_stage(event(15), NOW, LEADS, set()) == "180"
    assert AlertService.due_stage(event(14), NOW, LEADS, set()) == "120"
    assert AlertService.due_stage(event(13), NOW, LEADS, set()) == "60"
    assert AlertService.due_stage(event(12, 13), NOW, LEADS, set()) == "0"


def test_due_stage_stage_zero_threshold_is_15_minutes():
    assert AlertService.due_stage(event(12, 13), NOW, LEADS, set()) == "0"   # hodisa hozir boshlanadi
    assert AlertService.due_stage(event(12, 14), NOW, LEADS, set()) == "0"
    # 180/120/60 bosqichlar allaqachon yuborilgan, 20 daqiqa qoldi: 0-bosqich chegarasi (15 daq) hali kelmagan.
    assert AlertService.due_stage(event(12, 14), local_dt(2026, 6, 15, 11, 40), LEADS, {"60"}) is None
    # 15 daqiqa qolganda 0-bosqich yuboriladi.
    assert AlertService.due_stage(event(12, 14), local_dt(2026, 6, 15, 11, 45), LEADS, {"60"}) == "0"


def test_due_stage_ignores_started_recently_but_still_active():
    # Hodisa 10 daqiqa oldin boshlangan, hali tugamagan — 0-bosqich yuboriladi.
    assert AlertService.due_stage(event(11, 14), NOW, LEADS, set()) == "0"
    # 0-bosqich allaqachon yuborilgan bo‘lsa, boshqa hech narsa yuborilmaydi.
    assert AlertService.due_stage(event(11, 14), NOW, LEADS, {"0"}) is None


def test_due_stage_never_fires_for_finished_event():
    assert AlertService.due_stage(event(10, 11), NOW, LEADS, set()) is None
    # Tugash vaqti aynan hozir — ham yuborilmaydi.
    assert AlertService.due_stage(event(11, 12), NOW, LEADS, set()) is None
    assert AlertService.due_stage(event(10, 12), NOW, LEADS, {"0"}) is None


def test_due_stage_sends_each_stage_only_once():
    assert AlertService.due_stage(event(15), NOW, LEADS, {"180"}) is None
    assert AlertService.due_stage(event(14), NOW, LEADS, {"180"}) == "120"
    assert AlertService.due_stage(event(13), NOW, LEADS, {"180", "120"}) == "60"
    assert AlertService.due_stage(event(15), NOW, LEADS, {"180", "120"}) is None


def test_due_stage_skipped_larger_stage_never_fires_later_or_backwards():
    # 60-bosqich yuborilgan; 170 daqiqa qolganda 180/120 "orqaga" yuborilmaydi.
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 11, 10), LEADS, {"60"}) is None
    # 10 daqiqa qolganda faqat 0-bosqich (kichikroq) yuboriladi.
    assert AlertService.due_stage(event(14), local_dt(2026, 6, 15, 13, 50), LEADS, {"60"}) == "0"


def test_due_stage_picks_smallest_eligible_stage_when_probe_is_late():
    # 90 daqiqa qoldi: 180 va 120 chegaralari yetib kelgan, eng yaqini — 120.
    late_event = {"start": local_dt(2026, 6, 15, 13, 30), "end": local_dt(2026, 6, 15, 15, 0)}
    assert AlertService.due_stage(late_event, NOW, LEADS, set()) == "120"
    # 30 daqiqa qoldi: 180, 120, 60 yetib kelgan, 0 hali emas — 60 tanlanadi.
    ev = {"start": local_dt(2026, 6, 15, 13, 0), "end": local_dt(2026, 6, 15, 15, 0)}
    assert AlertService.due_stage(ev, local_dt(2026, 6, 15, 12, 30), LEADS, set()) == "60"
    # 10 daqiqa qoldi: 0-bosqich ham yetib keldi — eng kichigi 0.
    assert AlertService.due_stage(ev, local_dt(2026, 6, 15, 13, 50), LEADS, set()) == "0"


def test_due_stage_ignores_update_entries_in_sent_stages():
    # "update" yozuvi bosqichlar chegarasini pasaytirmaydi.
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 11, 10), LEADS, {"update"}) == "180"
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 12, 10), LEADS, {"update"}) == "120"


def test_due_stage_after_zero_stage_nothing_fires():
    assert AlertService.due_stage(event(12, 14), NOW, LEADS, {"0"}) is None
    assert AlertService.due_stage(event(16, 18), NOW, LEADS, {"0"}) is None


def test_due_stage_custom_and_malformed_lead_times():
    # 105 daqiqa qoldi: 240 yetib kelgan, 90 hali emas.
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 12, 15), [240, 90, 15], set()) == "240"
    # 70 daqiqa qoldi: 240 va 90 yetib kelgan, eng kichigi 90.
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 12, 50), [240, 90, 15], set()) == "90"
    # 5 daqiqa qoldi: eng kichik bosqich 15 tanlanadi.
    assert AlertService.due_stage(event(14, 16), local_dt(2026, 6, 15, 13, 55), [240, 90, 15], set()) == "15"
    # Takrorlar, manfiy qiymatlar va satr ko‘rinishidagi sonlar.
    ev = {"start": local_dt(2026, 6, 15, 13, 40), "end": local_dt(2026, 6, 15, 15, 0)}
    assert AlertService.due_stage(ev, NOW, [60, 180, 180, -5, "120"], set()) == "120"
    assert AlertService.due_stage(ev, NOW, [], set()) is None


def test_event_fingerprint_changes_with_event_data():
    events = sample_events()
    rain = events[0]
    fp = AlertService._event_fingerprint(rain)
    assert fp == AlertService._event_fingerprint(dict(rain))
    assert fp != AlertService._event_fingerprint({**rain, "probability": rain["probability"] + 10})
    assert fp != AlertService._event_fingerprint({**rain, "expected_amount": rain["expected_amount"] + 1})


# ===========================================================================
# Filtrlar: qualifies, global_allows, user_wants_*
# ===========================================================================
def test_qualifies_rain():
    alert = AlertService(None, None)
    assert alert.qualifies({"event_type": "rain", "probability": 50, "expected_amount": 0.1}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "rain", "probability": 49, "expected_amount": 0.5}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "rain", "probability": 80, "expected_amount": 0.05}, THRESHOLDS)


def test_qualifies_snow_and_custom_thresholds():
    alert = AlertService(None, None)
    assert alert.qualifies({"event_type": "snow", "probability": 45, "expected_amount": 0.1}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "snow", "probability": 44, "expected_amount": 0.5}, THRESHOLDS)
    strict = {**THRESHOLDS, "rain_probability_threshold": 90, "snow_amount_threshold": 1.0}
    assert not alert.qualifies({"event_type": "rain", "probability": 80, "expected_amount": 2.0}, strict)
    assert not alert.qualifies({"event_type": "snow", "probability": 80, "expected_amount": 0.9}, strict)


def test_qualifies_mixed_uses_stricter_of_rain_and_snow():
    alert = AlertService(None, None)
    assert alert.qualifies({"event_type": "mixed", "probability": 45, "expected_amount": 0.1}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "mixed", "probability": 44, "expected_amount": 0.1}, THRESHOLDS)
    custom = {**THRESHOLDS, "rain_probability_threshold": 70, "snow_probability_threshold": 40}
    assert alert.qualifies({"event_type": "mixed", "probability": 40, "expected_amount": 0.1}, custom)
    assert not alert.qualifies({"event_type": "mixed", "probability": 39, "expected_amount": 0.1}, custom)


def test_qualifies_freezing_rain_and_unknown():
    alert = AlertService(None, None)
    assert alert.qualifies({"event_type": "freezing_rain", "probability": 50, "expected_amount": 0.1}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "rain", "probability": 80, "expected_amount": 0.0}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "unknown", "probability": 100, "expected_amount": 10.0}, THRESHOLDS)
    assert not alert.qualifies({"event_type": "hail", "probability": 100, "expected_amount": 10.0}, THRESHOLDS)


def test_global_allows_respects_flags():
    assert AlertService.global_allows({}, "rain") is True
    assert AlertService.global_allows({}, "snow") is True
    assert AlertService.global_allows({"rain_alert_enabled": 0}, "rain") is False
    assert AlertService.global_allows({"rain_alert_enabled": "0"}, "rain") is False
    assert AlertService.global_allows({"rain_alert_enabled": 0}, "snow") is True
    assert AlertService.global_allows({"mixed_alert_enabled": 0}, "mixed") is False
    assert AlertService.global_allows({"freeze_alert_enabled": 0}, "freezing_rain") is False
    assert AlertService.global_allows({}, "unknown") is False


def test_user_wants_event_respects_master_and_specific_toggles():
    assert AlertService.user_wants_event({}, "rain") is True
    assert AlertService.user_wants_event({}, "snow") is True
    assert AlertService.user_wants_event({"notify_enabled": 0}, "rain") is False
    assert AlertService.user_wants_event({"notify_enabled": 1, "rain_alerts": 0}, "rain") is False
    assert AlertService.user_wants_event({"notify_enabled": 1, "rain_alerts": 0}, "snow") is True
    assert AlertService.user_wants_event({"snow_alerts": 0}, "snow") is False
    assert AlertService.user_wants_event({"mixed_alerts": 0}, "mixed") is False
    assert AlertService.user_wants_event({"freeze_alerts": 0}, "freezing_rain") is False
    assert AlertService.user_wants_event({}, "unknown") is False


def test_user_wants_hazard_defaults_and_toggles():
    for hazard_type in ("thunderstorm", "wind", "fog", "freeze", "heat", "cold"):
        assert AlertService.user_wants_hazard({}, hazard_type) is True
    # temp_change uchun alohida sozlama yo‘q — umumiy bildirishnomaga bo‘ysunadi.
    assert AlertService.user_wants_hazard({}, "temp_change") is True
    assert AlertService.user_wants_hazard({"notify_enabled": 0}, "temp_change") is False
    assert AlertService.user_wants_hazard({"notify_enabled": 0}, "wind") is False
    assert AlertService.user_wants_hazard({"wind_alerts": 0}, "wind") is False
    assert AlertService.user_wants_hazard({"wind_alerts": 0}, "thunderstorm") is True
    assert AlertService.user_wants_hazard({"thunderstorm_alerts": 0}, "thunderstorm") is False
    assert AlertService.user_wants_hazard({"fog_alerts": 0}, "fog") is False
    assert AlertService.user_wants_hazard({"heat_alerts": 0}, "heat") is False
    assert AlertService.user_wants_hazard({"cold_alerts": 0}, "cold") is False
    assert AlertService.user_wants_hazard({"freeze_alerts": 0}, "freeze") is False


# ===========================================================================
# significant_change
# ===========================================================================
def old_row_for(ev: dict, *, start=None, end=None, probability=None, amount=None, kind=None) -> dict:
    return {
        "start_time": (start or ev["start"]).isoformat(),
        "end_time": (end or ev["end"]).isoformat(),
        "probability": ev.get("probability", 0) if probability is None else probability,
        "expected_amount": ev.get("expected_amount", 0.0) if amount is None else amount,
        "metadata": json.dumps({"kind": kind if kind is not None else ev.get("kind")}),
    }


def test_significant_change_requires_old_row_and_detects_no_change():
    ev = event(14, 15) | {"probability": 70, "expected_amount": 1.5, "kind": "rain"}
    assert AlertService.significant_change(None, ev, THRESHOLDS) is False
    assert AlertService.significant_change(old_row_for(ev), ev, THRESHOLDS) is False
    assert AlertService.significant_change({"start_time": "buzuq"}, ev, THRESHOLDS) is False


def test_significant_change_time_shifts():
    ev = event(14, 15) | {"probability": 70, "expected_amount": 1.5, "kind": "rain"}
    old = old_row_for(ev)
    # 30 daqiqa — sezilarli, 29 daqiqa — yo‘q.
    assert AlertService.significant_change(old, {**ev, "start": ev["start"] + timedelta(minutes=30)}, THRESHOLDS) is True
    assert AlertService.significant_change(old, {**ev, "start": ev["start"] + timedelta(minutes=29)}, THRESHOLDS) is False
    assert AlertService.significant_change(old, {**ev, "end": ev["end"] + timedelta(minutes=30)}, THRESHOLDS) is True
    assert AlertService.significant_change(old, {**ev, "end": ev["end"] - timedelta(minutes=29)}, THRESHOLDS) is False
    # Vaqt mintaqasi UTC ko‘rinishida saqlangan bo‘lsa ham farq to‘g‘ri hisoblanadi.
    utc_old = old_row_for(ev, start=to_utc(ev["start"]), end=to_utc(ev["end"]))
    assert utc_old["start_time"].endswith("+00:00")
    assert AlertService.significant_change(utc_old, ev, THRESHOLDS) is False
    # Maxsus chegara: 10 daqiqa.
    custom = {**THRESHOLDS, "update_significant_minutes": 10}
    assert AlertService.significant_change(old, {**ev, "start": ev["start"] + timedelta(minutes=15)}, custom) is True
    assert AlertService.significant_change(old, {**ev, "start": ev["start"] + timedelta(minutes=9)}, custom) is False


def test_significant_change_amount_probability_and_kind():
    ev = event(14, 15) | {"probability": 70, "expected_amount": 1.5, "kind": "rain"}
    old = old_row_for(ev)
    assert AlertService.significant_change(old, {**ev, "expected_amount": 2.5}, THRESHOLDS) is True
    assert AlertService.significant_change(old, {**ev, "expected_amount": 2.4}, THRESHOLDS) is False
    assert AlertService.significant_change(old, {**ev, "probability": 95}, THRESHOLDS) is True
    assert AlertService.significant_change(old, {**ev, "probability": 45}, THRESHOLDS) is True
    assert AlertService.significant_change(old, {**ev, "probability": 94}, THRESHOLDS) is False
    # Tur o‘zgarishi (yomg‘ir -> kuchli yomg‘ir) ham sezilarli.
    assert AlertService.significant_change(old, {**ev, "kind": "heavy_rain"}, THRESHOLDS) is True
    # Buzuq metadata xato bermaydi.
    assert AlertService.significant_change({**old, "metadata": "not-json"}, ev, THRESHOLDS) is False


# ===========================================================================
# Xabar yuborish (send_text)
# ===========================================================================
def _failing(exc_factory, until_attempt: int = 0):
    state = {"calls": 0}

    async def fake_send(chat_id: int, text: str, **kwargs):
        state["calls"] += 1
        if state["calls"] > until_attempt:
            raise exc_factory()
        state["calls"] = 0
        return None

    return fake_send, state


def _method() -> SendMessage:
    return SendMessage(chat_id=USER_ID, text="test")


async def test_send_text_success(repo):
    bot = _Bot()
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is True
    assert bot.messages[-1]["chat_id"] == USER_ID
    assert bot.messages[-1]["text"] == "Salom"


async def test_send_text_forbidden_marks_user_blocked(repo, monkeypatch):
    await add_user_with_location(repo, USER_ID)
    bot = _Bot()

    async def forbidden(chat_id: int, text: str, **kwargs):
        raise TelegramForbiddenError(_method(), "Forbidden: bot was blocked by the user")

    bot.send_message = forbidden
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is False
    assert int((await repo.get_user(USER_ID))["is_blocked"]) == 1


async def test_send_text_chat_not_found_bad_request_marks_blocked(repo):
    await add_user_with_location(repo, USER_ID)
    bot = _Bot()

    async def bad_request(chat_id: int, text: str, **kwargs):
        raise TelegramBadRequest(_method(), "Bad Request: chat not found")

    bot.send_message = bad_request
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is False
    assert int((await repo.get_user(USER_ID))["is_blocked"]) == 1


async def test_send_text_other_bad_request_does_not_block(repo):
    await add_user_with_location(repo, USER_ID)
    bot = _Bot()

    async def bad_request(chat_id: int, text: str, **kwargs):
        raise TelegramBadRequest(_method(), "Bad Request: message text is empty")

    bot.send_message = bad_request
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is False
    assert int((await repo.get_user(USER_ID))["is_blocked"]) == 0


async def test_send_text_retry_after_waits_and_retries(repo):
    bot = _Bot()
    calls = {"n": 0}

    async def flood(chat_id: int, text: str, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TelegramRetryAfter(_method(), "Too Many Requests", retry_after=0)
        bot.messages.append({"chat_id": chat_id, "text": text})

    bot.send_message = flood
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is True
    assert calls["n"] == 2
    assert len(bot.messages) == 1


async def test_send_text_generic_error_retries_once_and_gives_up(repo, monkeypatch):
    from services import alert_service as alert_module

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(alert_module.asyncio, "sleep", no_sleep)
    bot = _Bot()
    calls = {"n": 0}

    async def broken(chat_id: int, text: str, **kwargs):
        calls["n"] += 1
        raise ConnectionError("network")

    bot.send_message = broken
    alert = AlertService(bot, repo)
    assert await alert.send_text(USER_ID, "Salom") is False
    assert calls["n"] == 2


class _Bot:
    """Sodda bot taqlidi (xabarlarni yig‘adi)."""

    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.fail_for: set[int] = set()

    async def send_message(self, chat_id: int, text: str, **kwargs):
        if chat_id in self.fail_for:
            raise RuntimeError("yuborilmadi")
        self.messages.append({"chat_id": chat_id, "text": text, **kwargs})
        return None


# ===========================================================================
# Yog‘ingarchilik ogohlantirishlarini yuborish va yangilash
# ===========================================================================
async def test_send_precip_alert_logs_stage_only_after_success(repo):
    events = sample_events()
    rain = events[0]
    event_id, old = await repo.upsert_precipitation_event(db_event(rain), checked_at=NOW)
    assert old is None

    bot = _Bot()
    alert = AlertService(bot, repo)
    assert await alert.send_precip_alert(USER_ID, "Toshkent", "metric", event_id, rain, "180", NOW) is True
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == {"180"}
    assert "YOMG‘IR OGOHLANTIRISHI" in bot.messages[-1]["text"]
    fp = AlertService._event_fingerprint(rain)
    assert await repo.has_precip_notification_fingerprint(event_id, USER_ID, fp)

    # Yuborish muvaffaqiyatsiz bo‘lsa bosqich yozilmaydi.
    bot.fail_for.add(USER_ID)
    assert await alert.send_precip_alert(USER_ID, "Toshkent", "metric", event_id, rain, "120", NOW) is False
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == {"180"}


async def test_send_precip_alert_updated_logs_update_marker(repo):
    events = sample_events()
    rain = events[0]
    event_id, _ = await repo.upsert_precipitation_event(db_event(rain), checked_at=NOW)
    bot = _Bot()
    alert = AlertService(bot, repo)
    assert await alert.send_precip_alert(USER_ID, "Toshkent", "metric", event_id, rain, "update", NOW, updated=True) is True
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == {"update"}
    assert "Yangilangan prognoz" in bot.messages[-1]["text"]


async def test_maybe_send_precip_update_requires_sent_stage_and_change(repo):
    events = sample_events()
    rain = events[0]
    event_id, old = await repo.upsert_precipitation_event(db_event(rain), checked_at=NOW)
    assert old is None
    bot = _Bot()
    alert = AlertService(bot, repo)
    later = {**rain, "start": rain["start"] + timedelta(minutes=45), "end": rain["end"] + timedelta(minutes=45)}

    # Hech qanday bosqich yuborilmagan — yangilanish yuborilmaydi.
    dummy_old = {
        "start_time": rain["start"].isoformat(), "end_time": rain["end"].isoformat(),
        "probability": rain["probability"], "expected_amount": rain["expected_amount"],
        "metadata": json.dumps({"kind": rain.get("kind")}),
    }
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, later, dummy_old, set(), THRESHOLDS, NOW) is False
    # old_row yo‘q — yuborilmaydi.
    await repo.log_precip_notification(event_id, USER_ID, "180", "fp0")
    stages = await repo.get_precip_notification_stages(event_id, USER_ID)
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, later, None, stages, THRESHOLDS, NOW) is False
    # O‘zgarish sezilarli emas — yuborilmaydi.
    await repo.db.execute(
        "UPDATE precipitation_alert_log SET sent_at = ? WHERE event_id = ? AND user_id = ?",
        (iso_utc(NOW - timedelta(hours=3)), event_id, USER_ID),
    )
    old_row = {
        "start_time": later["start"].isoformat(), "end_time": later["end"].isoformat(),
        "probability": rain["probability"], "expected_amount": rain["expected_amount"],
        "metadata": json.dumps({"kind": rain.get("kind")}),
    }
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, later, old_row, stages, THRESHOLDS, NOW) is False
    assert bot.messages == []


async def test_maybe_send_precip_update_sends_once_then_cooldown_then_again(repo):
    events = sample_events()
    rain = events[0]
    event_id, old = await repo.upsert_precipitation_event(db_event(rain), checked_at=NOW)
    await repo.log_precip_notification(event_id, USER_ID, "180", "fp0")
    # Cooldown o‘tgan bo‘lishi uchun eski vaqtga surib qo‘yamiz.
    await repo.db.execute(
        "UPDATE precipitation_alert_log SET sent_at = ? WHERE event_id = ? AND user_id = ?",
        (iso_utc(NOW - timedelta(hours=3)), event_id, USER_ID),
    )
    later = {**rain, "start": rain["start"] + timedelta(minutes=45), "end": rain["end"] + timedelta(minutes=45)}
    # DB dagi eski yozuv bilan yangi hodisani solishtiramiz (90 daqiqa tolerantlik ichida).
    _, old_row = await repo.upsert_precipitation_event(db_event(later), checked_at=NOW)
    assert old_row is not None

    bot = _Bot()
    alert = AlertService(bot, repo)
    stages = await repo.get_precip_notification_stages(event_id, USER_ID)
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, later, old_row, stages, THRESHOLDS, NOW) is True
    assert len(bot.messages) == 1
    assert "Yangilangan prognoz" in bot.messages[0]["text"]
    assert "update" in await repo.get_precip_notification_stages(event_id, USER_ID)

    # Aynan shu o‘zgarish qayta yuborilmaydi (fingerprint), cooldown o‘tgan bo‘lsa ham.
    await repo.db.execute(
        "UPDATE precipitation_alert_log SET sent_at = ? WHERE event_id = ? AND user_id = ?",
        (iso_utc(NOW - timedelta(hours=3)), event_id, USER_ID),
    )
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, later, old_row, stages, THRESHOLDS, NOW) is False
    assert len(bot.messages) == 1

    # Yana bir sezilarli o‘zgarish, lekin cooldown ichida — yuborilmaydi.
    await repo.db.execute(
        "UPDATE precipitation_alert_log SET sent_at = ? WHERE event_id = ? AND user_id = ?",
        (iso_utc(NOW - timedelta(minutes=30)), event_id, USER_ID),
    )
    changed_again = {**later, "expected_amount": later["expected_amount"] + 3.0}
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, changed_again, old_row, stages, THRESHOLDS, NOW) is False
    assert len(bot.messages) == 1

    # Cooldown o‘tgach yangi o‘zgarish yuboriladi.
    await repo.db.execute(
        "UPDATE precipitation_alert_log SET sent_at = ? WHERE event_id = ? AND user_id = ?",
        (iso_utc(NOW - timedelta(hours=2)), event_id, USER_ID),
    )
    assert await alert.maybe_send_precip_update(USER_ID, "Toshkent", "metric", event_id, changed_again, old_row, stages, THRESHOLDS, NOW) is True
    assert len(bot.messages) == 2


# ===========================================================================
# Boshqa xavfli hodisalar va havo sifati
# ===========================================================================
async def test_notify_hazard_sends_and_dedupes(repo):
    await add_user_with_location(repo, USER_ID)
    settings = await repo.get_user_settings(USER_ID)
    forecast = make_forecast(NOW, days=1, hour_overrides={14: {"weather_code": 95, "precipitation_probability": 80}})
    hazard = next(h for h in detect_hazards(forecast, now=to_utc(NOW)) if h["hazard_type"] == "thunderstorm")

    bot = _Bot()
    alert = AlertService(bot, repo)
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, settings, NOW) is True
    assert len(bot.messages) == 1
    assert "Momaqaldiroq" in bot.messages[0]["text"]
    assert await repo.was_weather_alert_sent(USER_ID, "thunderstorm", hazard["event_key"]) is True

    # Xuddi shu hodisa uchun takroriy ogohlantirish yuborilmaydi.
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, settings, NOW) is False
    assert len(bot.messages) == 1

    # Boshqa foydalanuvchi o‘z ogohlantirishini oladi.
    await add_user_with_location(repo, OTHER_USER_ID)
    other_settings = await repo.get_user_settings(OTHER_USER_ID)
    assert await alert.notify_hazard(OTHER_USER_ID, CITY_KEY, "Toshkent", "metric", hazard, other_settings, NOW) is True
    assert len(bot.messages) == 2


async def test_notify_hazard_respects_user_preferences_and_failed_send(repo):
    await add_user_with_location(repo, USER_ID)
    settings = await repo.get_user_settings(USER_ID)
    forecast = make_forecast(NOW, days=1, hour_overrides={14: {"weather_code": 95, "precipitation_probability": 80}})
    hazard = next(h for h in detect_hazards(forecast, now=to_utc(NOW)) if h["hazard_type"] == "thunderstorm")

    bot = _Bot()
    alert = AlertService(bot, repo)
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, {**settings, "thunderstorm_alerts": 0}, NOW) is False
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, {**settings, "notify_enabled": 0}, NOW) is False
    assert bot.messages == []

    # Yuborish muvaffaqiyatsiz bo‘lsa, hodisa yozilmaydi va keyin qayta urinish mumkin.
    bot.fail_for.add(USER_ID)
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, settings, NOW) is False
    assert await repo.was_weather_alert_sent(USER_ID, "thunderstorm", hazard["event_key"]) is False
    bot.fail_for.clear()
    assert await alert.notify_hazard(USER_ID, CITY_KEY, "Toshkent", "metric", hazard, settings, NOW) is True


def parsed_air(aqi: int | None) -> dict:
    data = AirQualityService.parse(make_air_raw(aqi))
    data["meta"] = {}
    return data


async def test_notify_air_quality_threshold_and_dedupe(repo):
    await add_user_with_location(repo, USER_ID)
    settings = await repo.get_user_settings(USER_ID)
    bot = _Bot()
    alert = AlertService(bot, repo)

    # AQI 180, chegara 151 — yuboriladi.
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(180), settings, 151, NOW) is True
    assert len(bot.messages) == 1
    assert "HAVO SIFATI OGOHLANTIRISHI" in bot.messages[0]["text"]
    # Xuddi shu kun va daraja uchun takror yuborilmaydi.
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(195), settings, 151, NOW) is False
    assert len(bot.messages) == 1
    # Ertasi kuni yana yuboriladi.
    tomorrow = local_dt(2026, 6, 16, 9, 0)
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(180), settings, 151, tomorrow) is True
    assert len(bot.messages) == 2


async def test_notify_air_quality_below_threshold_or_disabled(repo):
    await add_user_with_location(repo, USER_ID)
    settings = await repo.get_user_settings(USER_ID)
    bot = _Bot()
    alert = AlertService(bot, repo)

    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(120), settings, 151, NOW) is False
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(None), settings, 151, NOW) is False
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(180), {**settings, "air_quality_alerts": 0}, 151, NOW) is False
    assert await alert.notify_air_quality(USER_ID, CITY_KEY, "Toshkent", parsed_air(180), {**settings, "notify_enabled": 0}, 151, NOW) is False
    assert bot.messages == []
