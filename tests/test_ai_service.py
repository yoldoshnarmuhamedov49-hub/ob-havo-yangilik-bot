"""Meteora AI xizmati testlari: ichki yordamchi, LLM, xatolar, limitlar."""
from __future__ import annotations

from dataclasses import replace

import pytest

from services.ai_service import AIService, detect_city_in_question
from services.api_client import ApiError
from services.weather_service import WeatherService
from tests.conftest import (
    OTHER_USER_ID,
    USER_ID,
    FakeAirService,
    FakeApi,
    FakeWeatherService,
    local_dt,
    make_air_raw,
    make_forecast,
    make_rain_hour,
    make_snow_hour,
)
from utils.constants import UZBEK_CITIES, parse_bool

NOW = local_dt(2026, 6, 15, 12, 0)
LOCATION = {"city_name": "Toshkent", "latitude": 41.31, "longitude": 69.24}


def make_forecast_data(**overrides):
    hours = {
        14: make_rain_hour(rain_mm=1.5, probability=80),
        20: make_snow_hour(snow_cm=0.7, probability=75),
    }
    hours.update(overrides.pop("hours", {}))
    return make_forecast(NOW, days=15, hour_overrides=hours, **overrides)


def make_service(repo, settings, *, forecast=None, forecast_error=None, air_raw=None, air_error=None,
                 marine=None, api=None, ai_api_key=""):
    if ai_api_key:
        settings = replace(settings, ai_api_key=ai_api_key)
    weather = FakeWeatherService(forecast if forecast is not None else make_forecast_data(), forecast_error, marine=marine)
    air = FakeAirService(air_raw if air_raw is not None else make_air_raw(180), air_error)
    service = AIService(settings, repo, api or FakeApi(), weather, air)
    return service, weather, air, settings


@pytest.fixture
async def ai_user(repo, settings):
    await repo.ensure_user(USER_ID, username="ai_user", first_name="AI")
    return await repo.get_user_settings(USER_ID)


# ===========================================================================
# Shaharni savoldan aniqlash
# ===========================================================================
def test_detect_city_in_question():
    found = detect_city_in_question("Samarqandda yomg‘ir yog‘adimi?")
    samarqand = next(c for c in UZBEK_CITIES if c["name"] == "Samarqand")
    assert found == samarqand
    assert detect_city_in_question("Buxoroda havo qanday?")["name"] == "Buxoro"
    assert detect_city_in_question("Toshkentda shamol bormi?")["name"] == "Toshkent"
    assert detect_city_in_question("Berlin havo") is None
    assert detect_city_in_question("") is None


# ===========================================================================
# Sozlamalar, limitlar, bo‘sh savol
# ===========================================================================
async def test_ai_disabled_returns_notice_without_request(repo, ai_user, settings):
    await repo.update_ai_settings(111, enabled=0)
    service, weather, _air, _ = make_service(repo, settings)
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "vaqtincha o‘chirilgan" in text
    assert "Ob-havo bo‘limlari avvalgidek ishlaydi" in text
    assert weather.calls == 0
    assert await repo.get_ai_usage(USER_ID) == 0


async def test_ai_empty_question_returns_hint(repo, ai_user, settings):
    service, weather, _air, _ = make_service(repo, settings)
    for question in ("", "   ", "\n\t"):
        text = await service.answer(USER_ID, question, LOCATION, ai_user, now=NOW)
        assert "savolingizni yozing" in text
    assert weather.calls == 0
    assert await repo.get_ai_usage(USER_ID) == 0


async def test_ai_daily_limit_enforced(repo, ai_user, settings):
    await repo.update_ai_settings(111, max_requests_per_day=2)
    await repo.increment_ai_usage(USER_ID)
    await repo.increment_ai_usage(USER_ID)
    service, weather, _air, _ = make_service(repo, settings)
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "Kunlik AI limitiga yetdingiz (2 ta so‘rov)" in text
    assert weather.calls == 0
    assert await repo.get_ai_usage(USER_ID) == 2


async def test_ai_usage_incremented_and_limited_per_user(repo, ai_user, settings):
    await repo.update_ai_settings(111, max_requests_per_day=1)
    service, _weather, _air, _ = make_service(repo, settings)
    first = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "Kunlik AI limitiga" not in first
    second = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "Kunlik AI limitiga yetdingiz (1 ta so‘rov)" in second
    # Boshqa foydalanuvchining limiti mustaqil.
    await repo.ensure_user(OTHER_USER_ID, first_name="Boshqa")
    other_settings = await repo.get_user_settings(OTHER_USER_ID)
    other = await service.answer(OTHER_USER_ID, "Yomg‘ir bormi?", LOCATION, other_settings, now=NOW)
    assert "Kunlik AI limitiga" not in other
    assert await repo.get_ai_usage(USER_ID) == 1
    assert await repo.get_ai_usage(OTHER_USER_ID) == 1
    assert await repo.get_ai_usage(999) == 0


# ===========================================================================
# Ichki yordamchi: kalit so‘zlar bo‘yicha javoblar
# ===========================================================================
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Yomg‘ir yog‘adimi?", "Yomg‘ir bo‘yicha javob — Toshkent"),
        ("Yomg‘ir ehtimoli qanday?", "🌧 <b>Yomg‘ir</b>: 14:00 – 15:00"),
        ("Qor yog‘adimi?", "Qor bo‘yicha javob — Toshkent"),
        ("Qor bormi?", "❄️ <b>Qor</b>: 20:00 – 21:00"),
        ("Ogohlantirishlar bormi?", "OB-HAVO OGOHLANTIRISHLARI — TOSHKENT"),
        ("Havo sifati qanday?", "HAVO SIFATI — TOSHKENT"),
        ("AQI qancha?", "HAVO SIFATI — TOSHKENT"),
        ("To‘lqinlar qanday?", "to‘lqin ma’lumotlari mavjud emas"),
        ("Shamol qancha?", "Shamol bo‘yicha javob — Toshkent"),
        ("Quyosh chiqishi qachon?", "Quyosh chiqishi va botishi — Toshkent"),
        ("14 kunlik prognoz", "14 KUNLIK PROGNOZ — TOSHKENT"),
        ("3 kunlik ob-havo", "3 KUNLIK PROGNOZ — TOSHKENT"),
        ("Haftalik prognoz qanday?", "HAFTALIK PROGNOZ (7 KUN) — TOSHKENT"),
        ("Ertaga ob-havo qanday?", "📅 Ertaga ("),
        ("Bugun ob-havo qanday?", "BUGUNGI OB-HAVO — TOSHKENT"),
        ("Harorat qanday?", "Harorat va kiyim bo‘yicha javob — Toshkent"),
        ("Salom", "Assalomu alaykum! Men Meteora AI"),
        ("Ob-havo haqida nima bilasan?", "Yaqin yog‘ingarchilik signallari"),
    ],
)
async def test_internal_answer_keywords(repo, ai_user, settings, question, expected):
    service, weather, _air, _ = make_service(repo, settings)
    text = await service.answer(USER_ID, question, LOCATION, ai_user, now=NOW)
    assert expected in text, text
    assert weather.calls == 1
    assert "<b>" in text and "</b>" in text


async def test_internal_answer_wind_and_air_fallback_when_api_fails(repo, ai_user, settings):
    service, _weather, _air, _ = make_service(repo, settings, air_error=ApiError("down", "air"))
    text = await service.answer(USER_ID, "Havo sifati qanday?", LOCATION, ai_user, now=NOW)
    assert "Havo sifati ma’lumotlarini hozircha olib bo‘lmadi (API xatosi)" in text
    assert "o‘ylab topmayman" in text


async def test_internal_answer_no_rain_or_snow_when_forecast_dry(repo, ai_user, settings):
    dry = make_forecast(NOW, days=2)
    service, _weather, _air, _ = make_service(repo, settings, forecast=dry)
    rain = await service.answer(USER_ID, "Yomg‘ir yog‘adimi?", LOCATION, ai_user, now=NOW)
    assert "yomg‘ir hodisasi aniqlanmadi (API signal bermadi)" in rain
    snow = await service.answer(USER_ID, "Qor yog‘adimi?", LOCATION, ai_user, now=NOW)
    assert "qor yog‘ishi aniqlanmadi (API qor signali bermadi)" in snow
    assert "haroratning pastligi o‘zi qor yog‘ishini anglatmaydi" in snow


async def test_internal_answer_qor_wins_over_snowfall_zero_when_cold(repo, ai_user, settings):
    # Harorat sovuq, ammo API qor signali bermagan — qor javobi buni tan oladi.
    cold = make_forecast(NOW, days=2, hour_overrides={h: {"temperature_2m": -12.0} for h in range(48)})
    service, _weather, _air, _ = make_service(repo, settings, forecast=cold)
    text = await service.answer(USER_ID, "Qor yog‘adimi?", LOCATION, ai_user, now=NOW)
    assert "qor yog‘ishi aniqlanmadi" in text


async def test_internal_answer_waves_with_marine_data(repo, ai_user, settings):
    marine = {"current": {"wave_height": 1.4, "wave_direction": 270, "wave_period": 8}}
    service, _weather, _air, _ = make_service(repo, settings, marine=marine)
    text = await service.answer(USER_ID, "To‘lqinlar qanday?", LOCATION, ai_user, now=NOW)
    assert "To‘lqinlar — Toshkent" in text
    assert "1,4 m" in text and "8 s" in text and "G‘arb" in text
    assert "mavjud emas" not in text


# ===========================================================================
# Shahar savolda ko‘rsatilsa — o‘sha shahar ma’lumoti ishlatiladi
# ===========================================================================
async def test_city_in_question_overrides_user_location(repo, ai_user, settings):
    service, _weather, _air, _ = make_service(repo, settings)
    text = await service.answer(USER_ID, "Samarqandda yomg‘ir yog‘adimi?", LOCATION, ai_user, now=NOW)
    assert "Samarqand" in text
    assert "Toshkent" not in text


async def test_units_setting_used_in_internal_answer(repo, ai_user, settings):
    await repo.update_user_settings(USER_ID, units="imperial")
    user_settings = await repo.get_user_settings(USER_ID)
    service, _weather, _air, _ = make_service(repo, settings)
    text = await service.answer(USER_ID, "Harorat qanday?", LOCATION, user_settings, now=NOW)
    assert "°F" in text
    assert "°C" not in text


# ===========================================================================
# API xatolari va eskirgan kesh
# ===========================================================================
async def test_weather_api_error_returns_honest_message(repo, ai_user, settings):
    service, weather, _air, _ = make_service(repo, settings, forecast_error=ApiError("timeout", "forecast"))
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert text == (
        "⚠️ Ob-havo ma’lumotlarini hozircha olib bo‘lmadi (API vaqtincha javob bermadi).\n"
        "Iltimos, biroz keyin qayta urinib ko‘ring."
    )
    assert weather.calls == 1


async def test_stale_forecast_adds_warning_prefix(repo, ai_user, settings):
    stale_forecast = make_forecast(NOW, days=2, meta={"stale": True})
    service, _weather, _air, _ = make_service(repo, settings, forecast=stale_forecast)
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "eski keshdan" not in text
    assert "Yomg‘ir bo‘yicha javob — Toshkent" in text


# ===========================================================================
# Tashqi LLM (ixtiyoriy)
# ===========================================================================
async def test_llm_success_used_and_context_passed(repo, ai_user, settings):
    api = FakeApi({
        "choices": [{"message": {"content": "  <b>LLM javobi</b> — yomg‘ir mumkin.  "}}],
    })
    service, weather, _air, _ = make_service(repo, settings, api=api, ai_api_key="sk-test-secret-key")
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert text == "&lt;b&gt;LLM javobi&lt;/b&gt; — yomg‘ir mumkin."
    assert weather.calls == 1
    assert len(api.calls) == 1
    call = api.calls[0]
    assert call["service"] == "ai"
    assert call["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test-secret-key"
    payload = call["payload"]
    assert payload["messages"][1] == {"role": "user", "content": "Yomg‘ir bormi?"}
    system = payload["messages"][0]["content"]
    assert "HAQIQIY MA’LUMOTLAR" in system
    assert "Toshkent" in system
    assert payload["max_tokens"] == 650
    assert set(payload) == {"model", "messages", "temperature", "max_tokens"}


async def test_llm_custom_base_url_and_model_from_settings(repo, ai_user, settings):
    await repo.update_ai_settings(111, model="custom-model", base_url="https://llm.example.com/v1/", temperature=0.8)
    api = FakeApi({"choices": [{"message": {"content": "Javob"}}]})
    service, _weather, _air, settings2 = make_service(repo, settings, api=api, ai_api_key="sk-test-secret-key")
    text = await service.answer(USER_ID, "Harorat qanday?", LOCATION, ai_user, now=NOW)
    assert text == "Javob"
    call = api.calls[0]
    assert call["url"] == "https://llm.example.com/v1/chat/completions"
    assert call["payload"]["model"] == "custom-model"
    assert call["payload"]["temperature"] == 0.8


async def test_llm_failure_falls_back_to_internal_answer_with_notice(repo, ai_user, settings):
    api = FakeApi(error=ApiError("LLM down", "ai"))
    service, _weather, _air, _ = make_service(repo, settings, api=api, ai_api_key="sk-test-secret-key")
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert text.startswith("⚠️ <i>Tashqi AI xizmatiga ulanib bo‘lmadi; ichki ob-havo yordamchisi javobi:</i>\n\n")
    assert "Yomg‘ir bo‘yicha javob — Toshkent" in text


async def test_llm_malformed_or_empty_response_falls_back(repo, ai_user, settings):
    for bad_response in ({"choices": []}, {"choices": [{"message": {"content": "   "}}]}, {}, {"choices": [{}]}):
        api = FakeApi(bad_response)
        service, _weather, _air, _ = make_service(repo, settings, api=api, ai_api_key="sk-test-secret-key")
        text = await service.answer(USER_ID, "Qor bormi?", LOCATION, ai_user, now=NOW)
        assert "Tashqi AI xizmatiga ulanib bo‘lmadi" in text
        assert "Qor bo‘yicha javob — Toshkent" in text


async def test_llm_not_called_when_no_api_key(repo, ai_user, settings):
    api = FakeApi({"choices": [{"message": {"content": "Bo‘lmasligi kerak"}}]})
    service, _weather, _air, _ = make_service(repo, settings, api=api, ai_api_key="")
    text = await service.answer(USER_ID, "Yomg‘ir bormi?", LOCATION, ai_user, now=NOW)
    assert "Bo‘lmasligi kerak" not in text
    assert api.calls == []
    assert "Yomg‘ir bo‘yicha javob — Toshkent" in text


async def test_llm_stale_prefix_combines_with_llm_answer(repo, ai_user, settings):
    stale_forecast = make_forecast(NOW, days=2, meta={"stale": True})
    api = FakeApi({"choices": [{"message": {"content": "Eski ma’lumotga asoslangan javob"}}]})
    service, _weather, _air, _ = make_service(
        repo, settings, api=api, ai_api_key="sk-test-secret-key", forecast=stale_forecast
    )
    text = await service.answer(USER_ID, "Harorat qanday?", LOCATION, ai_user, now=NOW)
    assert "eski keshdan" not in text
    assert text == "Eski ma’lumotga asoslangan javob"


async def test_ai_settings_invalid_are_not_silently_ignored_by_service(repo, ai_user, settings):
    # AI xizmati o‘chirilgan bo‘lsa, LLM kaliti bo‘lsa ham so‘rov yuborilmaydi.
    await repo.update_ai_settings(111, enabled=0)
    api = FakeApi({"choices": [{"message": {"content": "X"}}]})
    service, weather, _air, _ = make_service(repo, settings, api=api, ai_api_key="sk-test-secret-key")
    text = await service.answer(USER_ID, "Harorat qanday?", LOCATION, ai_user, now=NOW)
    assert "vaqtincha o‘chirilgan" in text
    assert api.calls == [] and weather.calls == 0
