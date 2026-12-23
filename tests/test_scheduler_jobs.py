"""Scheduler rejalashtirish va vazifalar testlari."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from config import Settings
from scheduler.jobs import (
    SchedulerJobs,
    city_key_for,
    group_targets_by_city,
    hazard_globally_allowed,
    parse_hhmm,
)
from scheduler.manager import SchedulerManager
from tests.conftest import OTHER_USER_ID, USER_ID, add_user_with_location, local_dt, make_forecast
from utils.constants import DEFAULT_BOT_SETTINGS


@pytest.fixture
def sched_settings(tmp_path):
    return Settings(
        bot_token="123456789:AAH_test_token_abcdefghij",
        admin_ids=(999,),
        data_dir=tmp_path / "data",
        env="test",
        log_level="WARNING",
        default_timezone="Asia/Tashkent",
    )


def test_city_key_for():
    assert city_key_for(41.314, 69.241) == "41.31,69.24"
    assert city_key_for(39.654, 66.959) == "39.65,66.96"


def test_group_targets_by_city():
    targets = [
        {"user_id": 1, "latitude": 41.31, "longitude": 69.24, "city_name": "Toshkent"},
        {"user_id": 2, "latitude": 41.311, "longitude": 69.241, "city_name": "Toshkent"},
        {"user_id": 3, "latitude": 39.65, "longitude": 66.96, "city_name": "Samarqand"},
        {"user_id": 4, "city_name": "Buzuq"},
    ]
    groups = group_targets_by_city(targets)
    assert len(groups["41.31,69.24"]) == 2
    assert len(groups["39.65,66.96"]) == 1
    assert len(groups) == 2


def test_parse_hhmm():
    assert parse_hhmm("07:00") == (7, 0)
    assert parse_hhmm("20:00") == (20, 0)
    assert parse_hhmm(" 7:30 ") == (7, 30)
    assert parse_hhmm("25:00") is None
    assert parse_hhmm("7:60") is None
    assert parse_hhmm("") is None
    assert parse_hhmm(None) is None


def test_hazard_globally_allowed():
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "thunderstorm") is True
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "wind") is True
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "fog") is True
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "freeze") is True
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "heat") is True
    assert hazard_globally_allowed(DEFAULT_BOT_SETTINGS, "cold") is True

    settings_off = dict(DEFAULT_BOT_SETTINGS)
    settings_off["thunderstorm_alert_enabled"] = "0"
    assert hazard_globally_allowed(settings_off, "thunderstorm") is False
    assert hazard_globally_allowed(settings_off, "wind") is True


async def test_scheduler_manager_reschedule_monitor(repo, db, sched_settings):
    jobs = SchedulerJobs(
        sched_settings, repo, db, MagicMock(), MagicMock(), MagicMock(), MagicMock()
    )
    manager = SchedulerManager(jobs, repo, sched_settings)
    await manager.start()
    try:
        assert manager.reschedule_monitor(30) is False
        assert manager.reschedule_monitor(60) is True
        assert manager.reschedule_monitor(60) is False
        assert manager.status()["monitor_interval_minutes"] == 60
    finally:
        manager.shutdown()


async def test_scheduler_run_monitor_groups_same_city_and_skips_api_error(repo, db, sched_settings):
    from services.api_client import ApiError

    await add_user_with_location(repo, USER_ID, city="Toshkent", latitude=41.31, longitude=69.24)
    await add_user_with_location(repo, OTHER_USER_ID, city="Toshkent", latitude=41.31, longitude=69.24)

    now_local = local_dt(2026, 5, 1, 12, 0)
    weather_svc = MagicMock()
    weather_svc.get_forecast = AsyncMock(return_value=make_forecast(now_local))
    air_svc = MagicMock()
    air_svc.get_current = AsyncMock(return_value={"current": {"us_aqi": 40}})
    alert_svc = MagicMock()
    alert_svc.qualifies.return_value = False
    alert_svc.notify_hazard = AsyncMock(return_value=False)
    alert_svc.notify_air_quality = AsyncMock(return_value=False)

    jobs = SchedulerJobs(sched_settings, repo, db, weather_svc, air_svc, alert_svc, MagicMock())
    now_utc = datetime(2026, 5, 1, 7, 0, tzinfo=timezone.utc)
    summary = await jobs.run_monitor(now=now_utc)
    assert summary["groups"] == 1
    assert summary["failed"] == 0
    assert weather_svc.get_forecast.await_count == 1

    weather_svc.get_forecast = AsyncMock(side_effect=ApiError("timeout", "weather", 504))
    summary_fail = await jobs.run_monitor(now=now_utc)
    assert summary_fail["failed"] == 1
    assert summary_fail["alerts"] == 0


async def test_scheduler_send_due_reports(repo, db, sched_settings):
    await add_user_with_location(
        repo,
        USER_ID,
        city="Toshkent",
        settings_overrides={"daily_report": 1, "daily_time": "07:00", "evening_report": 0},
    )
    now_local = local_dt(2026, 5, 1, 7, 5)
    forecast = make_forecast(now_local)
    weather_svc = MagicMock()
    weather_svc.get_forecast = AsyncMock(return_value=forecast)
    air_svc = MagicMock()
    air_svc.get_current = AsyncMock(return_value={"current": {"us_aqi": 45}})
    alert_svc = MagicMock()
    alert_svc.send_text = AsyncMock(return_value=True)

    jobs = SchedulerJobs(sched_settings, repo, db, weather_svc, air_svc, alert_svc, MagicMock())
    # Toshkent UTC+5: 02:05 UTC == 07:05 local
    now_utc = datetime(2026, 5, 1, 2, 5, tzinfo=timezone.utc)
    first = await jobs.send_due_reports(now=now_utc)
    assert first["daily"] == 1
    assert first["evening"] == 0
    assert alert_svc.send_text.await_count == 1

    # Takroriy yuborilmasligi kerak
    second = await jobs.send_due_reports(now=now_utc)
    assert second["daily"] == 0
    assert alert_svc.send_text.await_count == 1


async def test_scheduler_run_news_respects_news_enabled(repo, db, sched_settings):
    news_svc = MagicMock()
    news_svc.fetch_all = AsyncMock(return_value={"sources": 2, "new": 1, "translated": 0, "delivered": 0, "errors": []})
    jobs = SchedulerJobs(sched_settings, repo, db, MagicMock(), MagicMock(), MagicMock(), news_svc)

    await repo.set_bot_setting("news_enabled", 0, 999)
    await jobs.run_news(deliver=True)
    news_svc.fetch_all.assert_awaited_with(deliver=False)

    await repo.set_bot_setting("news_enabled", 1, 999)
    await jobs.run_news(deliver=True)
    news_svc.fetch_all.assert_awaited_with(deliver=True)


async def test_scheduler_run_cleanup(repo, db, sched_settings):
    jobs = SchedulerJobs(sched_settings, repo, db, MagicMock(), MagicMock(), MagicMock(), MagicMock())
    result = await jobs.run_cleanup()
    assert isinstance(result, dict)
    assert result["errors"] == []
    assert result["backup"] is not None
    assert "cache_purged" in result
