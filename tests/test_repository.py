"""Ma’lumotlar bazasi repozitoriysi testlari (CRUD, huquqlar, hisobotlar, obuna, yangiliklar)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import (
    OTHER_USER_ID,
    OWNER_ID,
    USER_ID,
    add_user_with_location,
    local_dt,
)
from utils.constants import (
    AI_DEFAULT_MAX_REQUESTS_PER_DAY,
    DEFAULT_BOT_SETTINGS,
    DEFAULT_NEWS_SOURCES,
    DEFAULT_USER_SETTINGS,
)
from utils.time_utils import iso_utc

LAT = 41.31
LON = 69.24
CITY_KEY = "41.31,69.24"


def precip_event(
    start: datetime,
    end: datetime | None = None,
    *,
    city_key: str = CITY_KEY,
    event_type: str = "rain",
    probability: int = 70,
    amount: float = 1.2,
    unit: str = "mm",
    metadata: dict | None = None,
    latitude: float = LAT,
    longitude: float = LON,
) -> dict:
    return {
        "city_key": city_key,
        "latitude": latitude,
        "longitude": longitude,
        "event_type": event_type,
        "start": start,
        "end": end or start + timedelta(hours=1),
        "probability": probability,
        "expected_amount": amount,
        "amount_unit": unit,
        "metadata": metadata or {"kind": "rain"},
    }


# ===========================================================================
# Boshlang‘ich sozlamalar va global sozlamalar
# ===========================================================================
async def test_seed_defaults_creates_roles_owner_settings_sources_and_ai(repo):
    roles = await repo.list_roles()
    assert [r["code"] for r in roles] == ["owner", "super_admin", "moderator", "news_admin", "tech_admin"]
    assert roles[0]["permissions"] == ["*"]

    owner = await repo.get_admin(OWNER_ID)
    assert owner is not None and owner["role_code"] == "owner" and int(owner["is_active"]) == 1
    assert await repo.is_admin(OWNER_ID) is True
    assert await repo.has_permission(OWNER_ID, "any_permission_here") is True
    assert await repo.is_admin(USER_ID) is False

    settings = await repo.get_bot_settings()
    assert settings["monitor_interval_minutes"] == 30
    assert settings["lead_times_minutes"] == [180, 120, 60, 0]
    assert settings["daily_default_time"] == "07:00"
    assert settings["evening_default_time"] == "20:00"
    assert settings["rain_probability_threshold"] == 50
    assert settings["rain_alert_enabled"] == 1
    assert len(await repo.get_raw_bot_settings()) >= len(DEFAULT_BOT_SETTINGS)

    sources = await repo.list_news_sources()
    assert len(sources) == len(DEFAULT_NEWS_SOURCES)
    assert all(int(s["enabled"]) == 1 for s in sources)
    assert await repo.list_news_sources(enabled_only=True) == sources
    assert {s["category"] for s in sources} >= {"uzbekistan", "world", "ai", "tech", "science", "weather", "sport"}

    ai = await repo.get_ai_settings()
    assert int(ai["enabled"]) == 1
    assert ai["max_requests_per_day"] == AI_DEFAULT_MAX_REQUESTS_PER_DAY
    assert ai["system_prompt"]


async def test_seed_defaults_idempotent_and_restores_owner(repo, db):
    counts_before = (len(await repo.list_roles()), len(await repo.list_news_sources()))
    await db.execute("UPDATE admins SET is_active = 0 WHERE user_id = ?", (OWNER_ID,))
    await repo.seed_defaults([OWNER_ID])
    assert (len(await repo.list_roles()), len(await repo.list_news_sources())) == counts_before
    owner = await repo.get_admin(OWNER_ID)
    assert owner["role_code"] == "owner" and int(owner["is_active"]) == 1


async def test_bot_settings_typing_and_updates(repo):
    await repo.set_bot_setting("rain_probability_threshold", "65", updated_by=OWNER_ID)
    await repo.set_bot_setting("lead_times_minutes", "45, 15 ,45", updated_by=OWNER_ID)
    await repo.set_bot_setting("rain_alert_enabled", "0", updated_by=OWNER_ID)
    await repo.set_bot_setting("heavy_rain_threshold_mm", "9.5")
    await repo.set_bot_setting("daily_default_time", "06:30")
    settings = await repo.get_bot_settings()
    assert settings["rain_probability_threshold"] == 65
    assert settings["lead_times_minutes"] == [45, 15]
    assert settings["rain_alert_enabled"] == 0
    assert settings["heavy_rain_threshold_mm"] == 9.5
    assert settings["daily_default_time"] == "06:30"

    with pytest.raises(ValueError):
        await repo.set_bot_setting("mavjud_bolmagan_kalit", "1")


# ===========================================================================
# Foydalanuvchilar va sozlamalar
# ===========================================================================
async def test_ensure_user_creates_settings_with_admin_default_times(repo):
    await repo.set_bot_setting("daily_default_time", "06:30")
    await repo.set_bot_setting("evening_default_time", "19:45")
    user = await repo.ensure_user(USER_ID, username="ali", first_name="Ali", last_name="Valiyev", language_code="uz")
    assert user["user_id"] == USER_ID and user["username"] == "ali" and user["first_name"] == "Ali"
    assert user["created_at"] and user["last_seen_at"]

    settings = await repo.get_user_settings(USER_ID)
    assert settings["units"] == DEFAULT_USER_SETTINGS["units"]
    assert settings["notify_enabled"] == 1
    assert settings["daily_time"] == "06:30"
    assert settings["evening_time"] == "19:45"
    assert settings["news_alerts"] == 0

    # Qayta chaqirish profil ma’lumotlarini yangilaydi, dublikat yaratmaydi.
    await repo.ensure_user(USER_ID, username="ali2", first_name="Alisher")
    again = await repo.get_user(USER_ID)
    assert again["username"] == "ali2" and again["first_name"] == "Alisher" and again["last_name"] == "Valiyev"
    assert await repo.count_users() == 1


async def test_update_user_settings_validation_and_toggle(repo):
    await repo.ensure_user(USER_ID)
    updated = await repo.update_user_settings(
        USER_ID, units="imperial", rain_alerts=False, snow_alerts="0", daily_time="7:05", evening_time="21:30",
    )
    assert updated["units"] == "imperial"
    assert updated["rain_alerts"] == 0 and updated["snow_alerts"] == 0
    assert updated["daily_time"] == "07:05" and updated["evening_time"] == "21:30"
    assert (await repo.update_user_settings(USER_ID, daily_time="8.30"))["daily_time"] == "08:30"

    with pytest.raises(ValueError):
        await repo.update_user_settings(USER_ID, units="kelvin")
    with pytest.raises(ValueError):
        await repo.update_user_settings(USER_ID, daily_time="25:00")
    with pytest.raises(ValueError):
        await repo.update_user_settings(USER_ID, mavjud_bolmagan=1)

    assert await repo.toggle_user_setting(USER_ID, "rain_alerts") is True
    assert (await repo.get_user_settings(USER_ID))["rain_alerts"] == 1
    assert await repo.toggle_user_setting(USER_ID, "fog_alerts") is False
    assert (await repo.get_user_settings(USER_ID))["fog_alerts"] == 0
    with pytest.raises(ValueError):
        await repo.toggle_user_setting(USER_ID, "units")
    with pytest.raises(ValueError):
        await repo.toggle_user_setting(USER_ID, "yoq_kalit")


async def test_location_upsert_timezone_and_blocking(repo):
    await repo.ensure_user(USER_ID)
    loc = await repo.set_user_location(USER_ID, "Samarqand", 39.65, 66.96, "O‘zbekiston", "Samarqand viloyati", "Asia/Samarkand")
    assert loc["city_name"] == "Samarqand" and loc["latitude"] == 39.65 and loc["timezone"] == "Asia/Samarkand"

    loc = await repo.set_user_location(USER_ID, "Dubay", 25.2, 55.27, "BAA", "Dubay", "Asia/Dubai")
    assert loc["city_name"] == "Dubay" and loc["timezone"] == "Asia/Dubai"
    assert len(await repo.db.fetchall("SELECT * FROM user_locations WHERE user_id = ?", (USER_ID,))) == 1

    await repo.update_location_timezone(USER_ID, "Asia/Tashkent")
    assert (await repo.get_user_location(USER_ID))["timezone"] == "Asia/Tashkent"

    await repo.set_user_blocked(USER_ID, True)
    assert int((await repo.get_user(USER_ID))["is_blocked"]) == 1
    await repo.set_user_blocked(USER_ID, False)
    assert int((await repo.get_user(USER_ID))["is_blocked"]) == 0
    await repo.touch_user(USER_ID)


async def test_list_find_profile_and_broadcast_recipients(repo):
    await add_user_with_location(repo, USER_ID, city="Toshkent")
    await repo.ensure_user(OTHER_USER_ID, username="nodira", first_name="Nodira", last_name="Karimova")
    await add_user_with_location(repo, 444, city="Buxoro")
    await repo.set_user_blocked(444, True)

    users = await repo.list_users()
    assert {u["user_id"] for u in users} == {USER_ID, OTHER_USER_ID, 444}
    assert len(await repo.list_users(offset=1, limit=1)) == 1
    assert await repo.count_users() == 3

    assert [u["user_id"] for u in await repo.find_users_by_name("nodira")] == [OTHER_USER_ID]
    assert [u["user_id"] for u in await repo.find_users_by_name("Karimova")] == [OTHER_USER_ID]
    assert [u["user_id"] for u in await repo.find_users_by_name(f"user{USER_ID}")] == [USER_ID]

    profile = await repo.get_user_profile(USER_ID)
    assert profile["settings"]["units"] == "metric"
    assert profile["location"]["city_name"] == "Toshkent"
    assert isinstance(profile["subscriptions"], dict)
    assert await repo.get_user_profile(999999) is None

    # Bloklangan foydalanuvchi ommaviy xabarlarni olmaydi.
    assert await repo.get_broadcast_recipients() == [USER_ID, OTHER_USER_ID]


# ===========================================================================
# Monitoring va hisobot maqsadlari
# ===========================================================================
async def test_monitor_targets_filtering_and_fields(repo):
    await add_user_with_location(repo, USER_ID, city="Toshkent", timezone_name="Asia/Tashkent",
                                 settings_overrides={"units": "imperial"})
    await add_user_with_location(repo, OTHER_USER_ID, city="Samarqand", latitude=39.65, longitude=66.96,
                                 timezone_name="Asia/Samarkand", settings_overrides={"notify_enabled": 0})
    await add_user_with_location(repo, 444, city="Buxoro", latitude=39.77, longitude=64.42)
    await repo.set_user_blocked(444, True)
    await repo.ensure_user(555, first_name="Joylashuvsiz")  # manzilsiz foydalanuvchi

    targets = await repo.get_monitor_targets()
    assert [t["user_id"] for t in targets] == [USER_ID]
    target = targets[0]
    assert target["city_name"] == "Toshkent"
    assert target["timezone"] == "Asia/Tashkent"
    assert target["latitude"] == 41.31 and target["longitude"] == 69.24
    assert target["settings"]["units"] == "imperial"
    assert target["settings"]["notify_enabled"] == 1
    assert target["settings"]["rain_alerts"] == 1
    assert "daily_time" in target["settings"] and "news_alerts" in target["settings"]


async def test_report_targets_by_kind_and_time(repo):
    await add_user_with_location(repo, USER_ID, settings_overrides={"daily_time": "08:15", "evening_time": "21:00"})
    await add_user_with_location(repo, OTHER_USER_ID, settings_overrides={"daily_report": 0})
    await add_user_with_location(repo, 444, settings_overrides={"evening_report": 0})
    await repo.set_user_blocked(444, True)

    daily = await repo.get_report_targets("daily")
    assert [t["user_id"] for t in daily] == [USER_ID]
    assert daily[0]["report_time"] == "08:15"
    assert daily[0]["settings"]["daily_time"] == "08:15"

    evening = await repo.get_report_targets("evening")
    assert [t["user_id"] for t in evening] == [USER_ID, OTHER_USER_ID]
    assert evening[0]["report_time"] == "21:00"
    assert evening[1]["report_time"] == "20:00"
    assert all(t["settings"]["notify_enabled"] == 1 for t in evening)

    with pytest.raises(ValueError):
        await repo.get_report_targets("weekly")


async def test_news_subscribers_with_and_without_location(repo):
    await add_user_with_location(repo, USER_ID, timezone_name="Asia/Tashkent", settings_overrides={"news_alerts": 1})
    await repo.ensure_user(OTHER_USER_ID, first_name="Manzilsiz")
    await repo.update_user_settings(OTHER_USER_ID, news_alerts=1)
    await add_user_with_location(repo, 444, settings_overrides={"news_alerts": 0})
    await add_user_with_location(repo, 555, settings_overrides={"news_alerts": 1, "notify_enabled": 0})
    await add_user_with_location(repo, 666, settings_overrides={"news_alerts": 1})
    await repo.set_user_blocked(666, True)

    rows = await repo.get_news_subscribers()
    by_id = {r["user_id"]: r for r in rows}
    assert set(by_id) == {USER_ID, OTHER_USER_ID}
    assert by_id[USER_ID]["timezone"] == "Asia/Tashkent"
    assert by_id[USER_ID]["units"] == "metric"
    assert by_id[OTHER_USER_ID]["timezone"] is None


# ===========================================================================
# Yog‘ingarchilik hodisalari va takrorlarni cheklash
# ===========================================================================
async def test_precipitation_event_upsert_matches_updates_and_deactivates(repo):
    start = local_dt(2026, 6, 15, 14, 0)
    event_id, old = await repo.upsert_precipitation_event(precip_event(start), checked_at=start)
    assert old is None and event_id > 0

    # Aynan shu boshlanish — mavjud yozuv yangilanadi, eski qator qaytariladi.
    updated = precip_event(start, start + timedelta(hours=2), probability=90, amount=3.5)
    same_id, old = await repo.upsert_precipitation_event(updated)
    assert same_id == event_id and old is not None
    assert old["probability"] == 70 and old["expected_amount"] == 1.2
    row = (await repo.get_active_precip_events(CITY_KEY))[0]
    assert row["probability"] == 90 and row["expected_amount"] == 3.5 and row["amount_unit"] == "mm"
    assert row["end_time"] == (start + timedelta(hours=2)).isoformat()

    # 60 daqiqaga surilgan boshlanish (90 daqiqa tolerantlik ichida) — hali ham shu hodisa.
    shifted_id, old = await repo.upsert_precipitation_event(precip_event(start + timedelta(minutes=60)))
    assert shifted_id == event_id and old["probability"] == 90

    # Boshqa tur, boshqa shahar yoki 90 daqiqadan uzoq boshlanish — yangi hodisa.
    snow_id, _ = await repo.upsert_precipitation_event(precip_event(start, event_type="snow", metadata={"kind": "snow"}))
    other_city_id, _ = await repo.upsert_precipitation_event(precip_event(start, city_key="39.65,66.96", latitude=39.65, longitude=66.96))
    far_id, _ = await repo.upsert_precipitation_event(precip_event(start + timedelta(hours=4)))
    assert len({event_id, snow_id, other_city_id, far_id}) == 4

    # 10 daqiqalik tolerantlik bilan 30 daqiqa siljish endi yangi hodisa.
    strict_id, old = await repo.upsert_precipitation_event(precip_event(start + timedelta(minutes=30)), tolerance_minutes=10)
    assert strict_id not in {event_id, snow_id, other_city_id, far_id} and old is None

    # Faol ro‘yxatdan tashqarida qolganlar o‘chiriladi (faqat shu shahar ichida).
    deactivated = await repo.deactivate_missing_precip_events(CITY_KEY, [event_id])
    assert deactivated == 3  # snow, far, strict (other_city boshqa kalitda)
    active = await repo.get_active_precip_events(CITY_KEY)
    assert [r["id"] for r in active] == [event_id]
    assert {r["id"] for r in await repo.get_active_precip_events()} == {event_id, other_city_id}


async def test_precipitation_event_matching_uses_stored_timezone_offset(repo):
    # Toshkent bo‘lmagan mintaqa (masalan, Berlin +02:00) hodisalari ham to‘g‘ri solishtiriladi.
    berlin = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 6, 15, 14, 0, tzinfo=berlin)
    city_key = "52.52,13.40"
    event_id, _ = await repo.upsert_precipitation_event(precip_event(start, city_key=city_key, latitude=52.52, longitude=13.40))
    same_id, old = await repo.upsert_precipitation_event(
        precip_event(start + timedelta(minutes=30), city_key=city_key, latitude=52.52, longitude=13.40)
    )
    assert same_id == event_id and old is not None
    # UTC ko‘rinishida saqlangan bo‘lsa ham (Z) mos keladi.
    await repo.db.execute(
        "UPDATE precipitation_events SET start_time = ? WHERE id = ?",
        (iso_utc(start), event_id),
    )
    again_id, _ = await repo.upsert_precipitation_event(
        precip_event(start - timedelta(minutes=20), city_key=city_key, latitude=52.52, longitude=13.40)
    )
    assert again_id == event_id


async def test_precip_notification_helpers(repo):
    start = local_dt(2026, 6, 15, 14, 0)
    event_id, _ = await repo.upsert_precipitation_event(precip_event(start))
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == set()
    assert await repo.last_precip_notification_at(event_id, USER_ID) is None
    assert await repo.has_precip_notification(event_id, USER_ID, "180") is False

    await repo.log_precip_notification(event_id, USER_ID, "180", "fp-180")
    await repo.log_precip_notification(event_id, USER_ID, "update", "fp-update")
    assert await repo.has_precip_notification(event_id, USER_ID, "180") is True
    assert await repo.has_precip_notification(event_id, USER_ID, "120") is False
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == {"180", "update"}
    assert await repo.get_precip_notification_stages(event_id, OTHER_USER_ID) == set()
    assert await repo.last_precip_notification_at(event_id, USER_ID) is not None
    assert await repo.has_precip_notification_fingerprint(event_id, USER_ID, "fp-update") is True
    assert await repo.has_precip_notification_fingerprint(event_id, USER_ID, "boshqa") is False
    # Boshqa foydalanuvchi uchun yozuvlar mustaqil.
    await repo.log_precip_notification(event_id, OTHER_USER_ID, "60")
    assert await repo.get_precip_notification_stages(event_id, OTHER_USER_ID) == {"60"}
    assert await repo.get_precip_notification_stages(event_id, USER_ID) == {"180", "update"}


async def test_weather_alert_dedupe(repo):
    assert await repo.was_weather_alert_sent(USER_ID, "thunderstorm", "thunderstorm:2026061514") is False
    await repo.log_weather_alert(
        USER_ID, CITY_KEY, "thunderstorm", "thunderstorm:2026061514", title="Momaqaldiroq",
        message="matn", expires_at=iso_utc(local_dt(2026, 6, 15, 15, 0)), metadata={"hail": False},
    )
    assert await repo.was_weather_alert_sent(USER_ID, "thunderstorm", "thunderstorm:2026061514") is True
    assert await repo.was_weather_alert_sent(USER_ID, "wind", "thunderstorm:2026061514") is False
    assert await repo.was_weather_alert_sent(USER_ID, "thunderstorm", "boshqa") is False
    assert await repo.was_weather_alert_sent(OTHER_USER_ID, "thunderstorm", "thunderstorm:2026061514") is False


# ===========================================================================
# Hisobotlarni band qilish (claim/finish)
# ===========================================================================
async def test_claim_report_success_flow(repo):
    assert await repo.claim_report("daily", USER_ID, "2026-06-15") is True
    # Hozir "sending" holatida — 10 daqiqa ichida qayta band qilinmaydi.
    assert await repo.claim_report("daily", USER_ID, "2026-06-15") is False
    await repo.finish_report("daily", USER_ID, "2026-06-15", success=True)
    assert await repo.claim_report("daily", USER_ID, "2026-06-15") is False  # sent — boshqa hech qachon
    row = await repo.db.fetchone("SELECT * FROM daily_reports WHERE user_id = ? AND report_date = ?", (USER_ID, "2026-06-15"))
    assert row["status"] == "sent" and row["sent_at"] and row["attempts"] == 1
    # Boshqa kun, boshqa tur va boshqa foydalanuvchi mustaqil.
    assert await repo.claim_report("daily", USER_ID, "2026-06-16") is True
    assert await repo.claim_report("evening", USER_ID, "2026-06-15") is True
    assert await repo.claim_report("daily", OTHER_USER_ID, "2026-06-15") is True


async def test_claim_report_failure_retry_cooldown_and_attempt_limit(repo):
    date = "2026-06-15"

    async def backdate(minutes: int) -> None:
        await repo.db.execute(
            "UPDATE daily_reports SET last_attempt_at = ? WHERE user_id = ? AND report_date = ?",
            (iso_utc(datetime.now(timezone.utc) - timedelta(minutes=minutes)), USER_ID, date),
        )

    assert await repo.claim_report("daily", USER_ID, date, retry_after_minutes=10) is True
    await repo.finish_report("daily", USER_ID, date, success=False)
    row = await repo.db.fetchone("SELECT * FROM daily_reports WHERE user_id = ? AND report_date = ?", (USER_ID, date))
    assert row["status"] == "failed" and row["attempts"] == 1

    # 10 daqiqa o‘tmasdan qayta urinilmaydi.
    assert await repo.claim_report("daily", USER_ID, date) is False
    await backdate(11)
    assert await repo.claim_report("daily", USER_ID, date) is True
    assert (await repo.db.fetchone("SELECT attempts FROM daily_reports WHERE user_id = ? AND report_date = ?", (USER_ID, date)))["attempts"] == 2
    await repo.finish_report("daily", USER_ID, date, success=False)
    await backdate(11)
    assert await repo.claim_report("daily", USER_ID, date) is True
    await repo.finish_report("daily", USER_ID, date, success=False)
    # 3 urinishdan keyin boshqa urinilmaydi, hatto cooldown o‘tgan bo‘lsa ham.
    await backdate(24 * 60)
    assert await repo.claim_report("daily", USER_ID, date) is False
    assert (await repo.db.fetchone("SELECT attempts FROM daily_reports WHERE user_id = ? AND report_date = ?", (USER_ID, date)))["attempts"] == 3

    # Muvaffaqiyatsiz urinishdan keyin muvaffaqiyatli urinish "sent" ga o‘tkazadi.
    assert await repo.claim_report("evening", USER_ID, date) is True
    await repo.finish_report("evening", USER_ID, date, success=False)
    await repo.db.execute(
        "UPDATE evening_reports SET last_attempt_at = ? WHERE user_id = ? AND report_date = ?",
        (iso_utc(datetime.now(timezone.utc) - timedelta(minutes=30)), USER_ID, date),
    )
    assert await repo.claim_report("evening", USER_ID, date) is True
    await repo.finish_report("evening", USER_ID, date, success=True)
    assert await repo.claim_report("evening", USER_ID, date) is False

    with pytest.raises(ValueError):
        await repo.claim_report("weekly", USER_ID, date)


# ===========================================================================
# Adminlar, rollar va audit logi
# ===========================================================================
async def test_admin_roles_permissions_and_protections(repo):
    assert await repo.set_admin(USER_ID, "moderator", OWNER_ID) is None
    admin = await repo.get_admin(USER_ID)
    assert admin["role_code"] == "moderator" and int(admin["is_active"]) == 1
    assert await repo.is_admin(USER_ID) is True
    assert await repo.has_permission(USER_ID, "stats") is True
    assert await repo.has_permission(USER_ID, "news") is False
    assert await repo.has_permission(USER_ID, "admins") is False
    assert await repo.has_permission(OTHER_USER_ID, "stats") is False

    # Rolni yangilash.
    await repo.set_admin(USER_ID, "news_admin", OWNER_ID)
    assert await repo.has_permission(USER_ID, "news") is True
    assert await repo.has_permission(USER_ID, "stats") is True
    assert await repo.has_permission(USER_ID, "broadcast") is False

    # Vaqtincha o‘chirish / yoqish.
    assert await repo.toggle_admin_active(USER_ID) is False
    assert await repo.is_admin(USER_ID) is False
    assert await repo.has_permission(USER_ID, "news") is False
    assert await repo.toggle_admin_active(USER_ID) is True
    assert await repo.is_admin(USER_ID) is True

    # Himoyalangan amallar.
    with pytest.raises(PermissionError):
        await repo.set_admin(OTHER_USER_ID, "owner", OWNER_ID)
    with pytest.raises(ValueError):
        await repo.set_admin(OTHER_USER_ID, "mavjud_emas", OWNER_ID)
    with pytest.raises(PermissionError):
        await repo.set_admin(OWNER_ID, "moderator", OWNER_ID)
    with pytest.raises(PermissionError):
        await repo.remove_admin(OWNER_ID)
    with pytest.raises(PermissionError):
        await repo.toggle_admin_active(OWNER_ID)

    admins = await repo.list_admins()
    assert [a["user_id"] for a in admins] == [OWNER_ID, USER_ID]
    assert admins[0]["role_code"] == "owner" and admins[0]["permissions"] == ["*"]

    await repo.remove_admin(USER_ID)
    assert await repo.is_admin(USER_ID) is False
    assert await repo.get_admin(USER_ID) is None


async def test_admin_audit_log(repo):
    assert await repo.count_admin_logs() == 0
    await repo.log_admin(OWNER_ID, "sozlama", "monitor_interval_minutes = 60")
    await repo.log_admin(OWNER_ID, "kanal_qoshish", "x" * 3000)
    await repo.log_admin(USER_ID, "broadcast", "matn")
    assert await repo.count_admin_logs() == 3
    logs = await repo.get_admin_logs(limit=2)
    assert [l["admin_id"] for l in logs] == [USER_ID, OWNER_ID]
    assert logs[1]["action"] == "kanal_qoshish"
    assert len(logs[1]["details"]) == 2000
    assert len(await repo.get_admin_logs(limit=10, offset=2)) == 1
    assert r"chat_id" not in (await repo.get_admin_logs(limit=1))[0]["details"]


# ===========================================================================
# Majburiy obuna kanallari
# ===========================================================================
async def test_required_channels_and_subscription_cache(repo):
    await repo.ensure_user(USER_ID)
    assert await repo.list_required_channels(enabled_only=True) == []
    assert await repo.get_cached_subscription_ok(USER_ID) is True

    channel_id = await repo.add_required_channel("-1001234567890", "Meteora Yangiliklari", "@meteora_news", None, OWNER_ID)
    channel = await repo.get_required_channel(channel_id)
    assert channel["title"] == "Meteora Yangiliklari" and channel["invite_link"] == "https://t.me/meteora_news"
    assert int(channel["enabled"]) == 1
    with pytest.raises(ValueError):
        await repo.add_required_channel("-1001234567890", "Takror", None, None, OWNER_ID)

    # Obuna bo‘lmaguncha kesh "yo‘q" deydi.
    assert await repo.get_cached_subscription_ok(USER_ID) is False
    assert await repo.get_user_subscriptions(USER_ID) == {}

    with pytest.raises(ValueError):
        await repo.set_subscription_status(USER_ID, channel_id, "noma’lum")
    await repo.set_subscription_status(USER_ID, channel_id, "pending")
    subs = await repo.get_user_subscriptions(USER_ID)
    assert subs[channel_id]["status"] == "pending" and subs[channel_id]["title"] == "Meteora Yangiliklari"
    assert subs[channel_id]["joined_at"] is None
    assert await repo.get_cached_subscription_ok(USER_ID) is False

    await repo.set_subscription_status(USER_ID, channel_id, "subscribed")
    subs = await repo.get_user_subscriptions(USER_ID)
    assert subs[channel_id]["status"] == "subscribed" and subs[channel_id]["joined_at"] is not None
    assert await repo.get_cached_subscription_ok(USER_ID) is True

    # Holat "pending" ga qaytsa ham joined_at saqlanadi.
    await repo.set_subscription_status(USER_ID, channel_id, "pending")
    assert (await repo.get_user_subscriptions(USER_ID))[channel_id]["joined_at"] is not None
    assert await repo.get_cached_subscription_ok(USER_ID) is False

    # Kanalni vaqtincha o‘chirish tekshiruvni bekor qiladi.
    assert await repo.toggle_required_channel(channel_id) is False
    assert await repo.list_required_channels(enabled_only=True) == []
    assert await repo.get_cached_subscription_ok(USER_ID) is True
    assert await repo.toggle_required_channel(channel_id) is True

    # Eski checked_at keshlangan natijani haqiqiy emas qiladi.
    await repo.set_subscription_status(USER_ID, channel_id, "subscribed")
    await repo.db.execute(
        "UPDATE subscriptions SET checked_at = ? WHERE user_id = ? AND channel_id = ?",
        (iso_utc(datetime.now(timezone.utc) - timedelta(minutes=30)), USER_ID, channel_id),
    )
    assert await repo.get_cached_subscription_ok(USER_ID, max_age_minutes=5) is False

    updated = await repo.update_required_channel(channel_id, title="Yangi nom", invite_link="https://t.me/+abc")
    assert updated["title"] == "Yangi nom" and updated["invite_link"] == "https://t.me/+abc"
    with pytest.raises(ValueError):
        await repo.update_required_channel(channel_id, mavjud_bolmagan="x")
    with pytest.raises(ValueError):
        await repo.toggle_required_channel(999999)

    await repo.delete_required_channel(channel_id)
    assert await repo.list_required_channels() == []


# ===========================================================================
# Statistika
# ===========================================================================
async def test_stats_aggregate(repo):
    await add_user_with_location(repo, USER_ID)
    await add_user_with_location(repo, OTHER_USER_ID, city="Samarqand", latitude=39.65, longitude=66.96)
    await repo.set_user_blocked(OTHER_USER_ID, True)

    channel_id = await repo.add_required_channel("-100111", "Kanal", "@kanal", None, OWNER_ID)
    await repo.set_subscription_status(USER_ID, channel_id, "subscribed")
    await repo.set_subscription_status(OTHER_USER_ID, channel_id, "subscribed")

    start = local_dt(2026, 6, 15, 14, 0)
    rain_id, _ = await repo.upsert_precipitation_event(precip_event(start))
    snow_id, _ = await repo.upsert_precipitation_event(precip_event(start, event_type="snow", metadata={"kind": "snow"}))
    await repo.log_precip_notification(rain_id, USER_ID, "180")
    await repo.log_precip_notification(rain_id, USER_ID, "120")
    await repo.log_precip_notification(snow_id, USER_ID, "180")
    await repo.log_weather_alert(USER_ID, CITY_KEY, "wind", "wind:2026061515")
    await repo.claim_report("daily", USER_ID, "2026-06-15")
    await repo.finish_report("daily", USER_ID, "2026-06-15", success=True)
    broadcast_id = await repo.create_broadcast(OWNER_ID, "text", "Salom", None, [])
    await repo.update_broadcast_status(broadcast_id, "completed", sent_count=2, failed_count=1, completed=True)
    await repo.log_api("forecast", "/v1/forecast", "GET", 200, True, 120)
    await repo.log_api("forecast", "/v1/forecast", "GET", 500, False, 300, "Server error")

    stats = await repo.get_stats()
    assert stats["total_users"] == 2
    assert stats["blocked_users"] == 1
    assert stats["new_today"] == 2 and stats["new_week"] == 2 and stats["new_month"] == 2
    assert stats["active_users"] == 2
    assert stats["required_channels"] == 1
    assert stats["subscribed_users"] == 1  # bloklangan foydalanuvchi hisobga olinmaydi
    assert stats["active_cities"] == 2
    assert stats["rain_alerts"] == 2 and stats["snow_alerts"] == 1
    assert stats["precip_alerts"] == 3 and stats["weather_alerts"] == 1
    assert stats["report_messages"] == 1
    assert stats["broadcast_messages"] == 2
    assert stats["messages_sent"] == 2 + 1 + 1 + 3
    assert stats["api_requests"] == 2 and stats["api_errors"] == 1
    assert stats["today_new"] == 2


# ===========================================================================
# Yangiliklar
# ===========================================================================
async def test_news_sources_crud_and_news_items(repo):
    source_id = await repo.add_news_source("Test RSS", "https://example.com/rss.xml", "tech", "EN")
    source = await repo.get_news_source(source_id)
    assert source["name"] == "Test RSS" and source["language"] == "en" and int(source["enabled"]) == 1
    with pytest.raises(ValueError):
        await repo.add_news_source("Dublikat", "https://example.com/rss.xml", "tech", "en")

    await repo.update_news_source(source_id, enabled="0", name="Yangi RSS")
    assert int((await repo.get_news_source(source_id))["enabled"]) == 0
    assert all(s["id"] != source_id for s in await repo.list_news_sources(enabled_only=True))
    with pytest.raises(ValueError):
        await repo.update_news_source(source_id, mavjud_bolmagan="x")

    news_id, created = await repo.insert_news_item(
        source_id, "guid-1", "Original title", "Original summary", "https://example.com/1",
        "2026-06-15T10:00:00+00:00", "tech", "en",
    )
    assert created is True
    same_id, created_again = await repo.insert_news_item(
        source_id, "guid-1", "Boshqa", "Boshqa", None, None, "tech", "en",
    )
    assert same_id == news_id and created_again is False

    item = await repo.get_news_item(news_id)
    assert item["title"] == "Original title" and item["source_name"] == "Yangi RSS" and item["translated_title"] is None
    untranslated = await repo.get_untranslated_news()
    assert [u["id"] for u in untranslated] == [news_id]

    await repo.update_news_translation(news_id, "Tarjima sarlavha", "Tarjima matn", "uz")
    item = await repo.get_news_item(news_id)
    assert item["translated_title"] == "Tarjima sarlavha" and item["translated_lang"] == "uz"
    assert await repo.get_untranslated_news() == []

    uz_id, _ = await repo.insert_news_item(source_id, "guid-2", "O‘zbekcha", "Matn", None, "2026-06-15T12:00:00+00:00", "sport", "uz")
    assert await repo.count_news_items() == 2
    assert [n["id"] for n in await repo.get_news_items(category="sport")] == [uz_id]
    assert [n["id"] for n in await repo.get_news_items(category="tech")] == [news_id]
    assert len(await repo.get_news_items(limit=1)) == 1
    assert all(n["id"] != uz_id for n in await repo.get_untranslated_news())

    assert await repo.is_news_delivered(news_id, USER_ID) is False
    await repo.mark_news_delivered(news_id, USER_ID)
    await repo.mark_news_delivered(news_id, USER_ID)  # takror xato bermaydi
    assert await repo.is_news_delivered(news_id, USER_ID) is True
    assert await repo.is_news_delivered(news_id, OTHER_USER_ID) is False

    await repo.delete_news_source(source_id)
    assert await repo.get_news_source(source_id) is None


# ===========================================================================
# AI sozlamalari va foydalanish, API loglari, eshittirish
# ===========================================================================
async def test_ai_settings_validation_and_usage(repo):
    updated = await repo.update_ai_settings(
        OWNER_ID, model="gpt-4.1-mini", max_requests_per_day=35, temperature="0,7",
        base_url="https://api.example.com/v1/", provider="OpenAI", system_prompt="Sen ob-havo yordamchisisan.",
        enabled=True,
    )
    assert updated["model"] == "gpt-4.1-mini" and updated["max_requests_per_day"] == 35
    assert updated["temperature"] == 0.7 and updated["base_url"] == "https://api.example.com/v1"
    assert updated["provider"] == "openai" and updated["updated_by"] == OWNER_ID

    for bad in (
        {"max_requests_per_day": 0}, {"temperature": 2.5}, {"base_url": "ftp://example.com"},
        {"system_prompt": "qisqa"}, {"model": "  "}, {"provider": ""}, {"mavjud_bolmagan": 1},
    ):
        with pytest.raises(ValueError):
            await repo.update_ai_settings(OWNER_ID, **bad)

    disabled = await repo.update_ai_settings(OWNER_ID, enabled=0)
    assert int(disabled["enabled"]) == 0

    assert await repo.get_ai_usage(USER_ID, "2026-06-15") == 0
    assert await repo.increment_ai_usage(USER_ID, "2026-06-15") == 1
    assert await repo.increment_ai_usage(USER_ID, "2026-06-15") == 2
    assert await repo.get_ai_usage(USER_ID, "2026-06-15") == 2
    assert await repo.get_ai_usage(USER_ID, "2026-06-16") == 0
    assert await repo.get_ai_usage(OTHER_USER_ID, "2026-06-15") == 0
    assert await repo.increment_ai_usage(OTHER_USER_ID, "2026-06-15") == 1


async def test_api_logs_summary_and_recent_errors(repo):
    await repo.log_api("forecast", "/v1/forecast?latitude=41.31", "get", 200, True, 150)
    await repo.log_api("forecast", "/v1/forecast", "GET", 500, False, 350, "Server error")
    await repo.log_api("forecast", "/v1/forecast", "GET", 200, True, 110)
    await repo.log_api("geocoding", "https://geocoding-api.open-meteo.com/v1/search", "GET", 429, False, 90, "Rate limited")

    summary = await repo.get_api_summary(hours=24)
    assert set(summary) == {"forecast", "geocoding"}
    forecast = summary["forecast"]
    assert forecast["total"] == 3 and forecast["errors"] == 1
    assert forecast["avg_ms"] == round((150 + 350 + 110) / 3)
    assert forecast["last_success_status"] == 200 and forecast["last_success"]
    assert forecast["last_error_status"] == 500 and forecast["last_error_text"] == "Server error"
    geocoding = summary["geocoding"]
    assert geocoding["total"] == 1 and geocoding["errors"] == 1 and geocoding["last_error_status"] == 429

    errors = await repo.get_recent_api_errors(limit=5)
    assert [e["service"] for e in errors] == ["geocoding", "forecast"]
    assert len(await repo.get_recent_api_errors(limit=1)) == 1


async def test_broadcast_create_and_status(repo):
    broadcast_id = await repo.create_broadcast(
        OWNER_ID, "photo", "Rasmli xabar", "file_id_123", [[{"text": "Sayt", "url": "https://example.com"}]],
    )
    row = await repo.get_broadcast(broadcast_id)
    assert row["status"] == "pending" and row["content_type"] == "photo" and row["text"] == "Rasmli xabar"
    assert row["buttons"] == [[{"text": "Sayt", "url": "https://example.com"}]]
    assert row["completed_at"] is None

    await repo.update_broadcast_status(broadcast_id, "running", sent_count=5, failed_count=1)
    row = await repo.get_broadcast(broadcast_id)
    assert row["status"] == "running" and row["sent_count"] == 5 and row["failed_count"] == 1 and row["completed_at"] is None

    await repo.update_broadcast_status(broadcast_id, "completed", sent_count=10, failed_count=2, completed=True)
    row = await repo.get_broadcast(broadcast_id)
    assert row["status"] == "completed" and row["sent_count"] == 10 and row["failed_count"] == 2
    assert row["completed_at"] is not None
    assert await repo.get_broadcast(999999) is None
