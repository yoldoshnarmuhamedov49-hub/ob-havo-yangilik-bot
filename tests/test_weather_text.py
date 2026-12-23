"""O‘zbekcha ob-havo matnlarini formatlash testlari."""
from __future__ import annotations

from services.air_quality_service import AirQualityService
from services.precipitation_service import build_precipitation_events, detect_hazards
from tests.conftest import local_dt, make_air_raw, make_forecast, make_rain_hour, make_snow_hour, to_utc
from utils.weather_text import (
    build_ai_context,
    format_air_quality,
    format_air_quality_alert,
    format_alerts_overview,
    format_current_weather,
    format_daily_report,
    format_evening_report,
    format_forecast,
    format_hazard_alert,
    format_precip_alert,
    format_precip_forecast,
    format_sun_times,
    format_today_weather,
)

NOW = local_dt(2026, 6, 15, 12, 0)


def sample_forecast(now=NOW, **kwargs):
    hours = {
        14: make_rain_hour(rain_mm=1.0),
        15: make_rain_hour(rain_mm=0.6),
        20: make_snow_hour(snow_cm=0.8),
        21: make_snow_hour(snow_cm=0.4),
        30: {"temperature_2m": 39.0, "apparent_temperature": 41.0, "weather_code": 95,
             "precipitation_probability": 80, "wind_gusts_10m": 70.0},
    }
    hours.update(kwargs.pop("hour_overrides", {}))
    days = {0: {"weather_code": 63, "rain_sum": 2.5, "precipitation_sum": 2.5,
                "precipitation_probability_max": 70}}
    days.update(kwargs.pop("day_overrides", {}))
    return make_forecast(now, hour_overrides=hours, day_overrides=days, **kwargs)


def sample_air(aqi: int = 42) -> dict:
    parsed = AirQualityService.parse(make_air_raw(aqi))
    parsed["meta"] = {}
    return parsed


# ---------------------------------------------------------------------------
# Hozirgi ob-havo
# ---------------------------------------------------------------------------
def test_current_weather_contains_marine_wave_data():
    marine = {"current": {"wave_height": 1.2, "wave_direction": 180, "wave_period": 6.5}}
    text = format_current_weather(sample_forecast(), "Toshkent", "metric", marine=marine, air=sample_air(), now=NOW)
    assert "TOSHKENT — HOZIRGI OB-HAVO" in text
    assert "+24°C" in text
    assert "Asosan musaffo" in text
    assert "Namlik: 45%" in text
    assert "AQI 42" in text
    assert "To‘lqin balandligi: 1,2 m" in text
    assert "To‘lqin yo‘nalishi" in text
    assert "To‘lqin davri: 6 s" in text


def test_current_weather_inland_shows_unavailable_marine_not_invented():
    text = format_current_weather(sample_forecast(), "Toshkent", "metric", marine=None, air=None, now=NOW)
    assert "To‘lqinlar:" in text
    assert "mavjud emas" in text
    assert "To‘lqin balandligi" not in text
    assert "Havo sifati:" not in text


def test_current_weather_inland_with_null_wave_values_shows_unavailable():
    marine = {"current": {"wave_height": None, "wave_direction": None, "wave_period": None}}
    text = format_current_weather(sample_forecast(), "Toshkent", "metric", marine=marine, now=NOW)
    assert "mavjud emas" in text or "aniqlanmagan" in text
    assert "To‘lqin balandligi" not in text


def test_current_weather_imperial_units():
    text = format_current_weather(
        sample_forecast(current={"temperature_2m": 86.0, "apparent_temperature": 86.0}),
        "Toshkent", "imperial", now=NOW,
    )
    # Formatlash funksiyasi har doim °C/°F ni tanlaydi; imperial rejimda °F bo‘lishi shart.
    assert "°F" in text
    assert "milya/soat" in text


def test_current_weather_marks_stale_cache():
    forecast = sample_forecast(meta={"stale": True})
    text = format_current_weather(forecast, "Toshkent", "metric", now=NOW)
    assert "eski keshdan" in text


# ---------------------------------------------------------------------------
# Bugungi ob-havo
# ---------------------------------------------------------------------------
def test_today_weather_has_all_day_parts_and_precip_separation():
    text = format_today_weather(sample_forecast(), "Toshkent", "metric", air=sample_air(), now=NOW)
    assert "BUGUNGI OB-HAVO — TOSHKENT" in text
    for part in ("Ertalab", "Kunduz", "Kechki", "Tungi"):
        assert part in text
    assert "Yomg‘ir ehtimoli" in text
    assert "Qor ehtimoli" in text
    assert "API qor signali bermadi" in text  # bugun API qor signali yo‘q
    assert "15-iyun" in text


# ---------------------------------------------------------------------------
# Prognozlar
# ---------------------------------------------------------------------------
def test_forecast_days_count():
    forecast = sample_forecast()
    for days, expected_title in ((3, "3 KUNLIK PROGNOZ"), (7, "HAFTALIK PROGNOZ (7 KUN)"), (14, "14 KUNLIK PROGNOZ")):
        text = format_forecast(forecast, "Toshkent", "metric", days=days, now=NOW)
        assert expected_title in text
        assert text.count("<b>📅 ") == days
    assert "17-iyun" in format_forecast(forecast, "Toshkent", "metric", days=7, now=NOW)
    assert "28-iyun" in format_forecast(forecast, "Toshkent", "metric", days=14, now=NOW)  # 15-iyun + 13 kun


def test_forecast_snow_day_shows_snow_probability_separately():
    forecast = make_forecast(
        NOW, days=7,
        day_overrides={1: {"weather_code": 71, "snowfall_sum": 1.2, "precipitation_sum": 1.2,
                           "precipitation_probability_max": 65, "rain_sum": 0.0}},
    )
    text = format_forecast(forecast, "Toshkent", "metric", days=7, now=NOW)
    assert "❄️ Qor: 65%" in text
    assert "Yomg‘ir: 0%" in text


# ---------------------------------------------------------------------------
# Yomg‘ir / qor prognozlari
# ---------------------------------------------------------------------------
def test_rain_forecast_contains_only_rain_events():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    text = format_precip_forecast(forecast, "Toshkent", "metric", "rain", events, [], now=NOW)
    assert "YOMG‘IR PROGNOZI — TOSHKENT" in text
    assert "🌧 <b>Yomg‘ir</b> kutilmoqda" in text
    assert "14:00 – 16:00" in text
    assert "1,6 mm" in text
    assert "Qor kutilmoqda" not in text
    assert "kutilmayapti" in text.split("Ertaga")[-1]


def test_snow_forecast_contains_only_snow_events():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    text = format_precip_forecast(forecast, "Toshkent", "metric", "snow", events, [], now=NOW)
    assert "QOR PROGNOZI — TOSHKENT" in text
    assert "❄️ <b>Qor</b> kutilmoqda" in text
    assert "20:00 – 22:00" in text
    assert "1,2 sm" in text
    assert "Yomg‘ir</b> kutilmoqda" not in text


def test_snow_forecast_says_no_snow_while_rain_is_forecast():
    forecast = make_forecast(NOW, days=2, hour_overrides={14: make_rain_hour(rain_mm=2.0)})
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    text = format_precip_forecast(forecast, "Toshkent", "metric", "snow", events, [], now=NOW)
    assert "qor yog‘ishi kutilmayapti" in text
    assert "Qor kutilmoqda" not in text


# ---------------------------------------------------------------------------
# Ogohlantirishlar va hisobotlar
# ---------------------------------------------------------------------------
def test_precip_alert_text_rain_snow_stages_and_unknown():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    rain_event, snow_event = events[0], events[1]

    rain_text = format_precip_alert(rain_event, "Toshkent", "metric", stage="180", now=NOW)
    assert "YOMG‘IR OGOHLANTIRISHI" in rain_text
    assert "Yomg‘ir" in rain_text
    assert "3 soat oldin" in rain_text
    assert "1,6 mm" in rain_text
    assert "Yangilangan prognoz" not in rain_text

    snow_text = format_precip_alert(snow_event, "Toshkent", "metric", stage="60", updated=True, now=NOW)
    assert "QOR OGOHLANTIRISHI" in snow_text
    assert "Qor" in snow_text
    assert "1 soat oldin" in snow_text
    assert "Yangilangan prognoz" in snow_text
    assert "1,2 sm" in snow_text

    unknown_event = {
        "event_type": "unknown", "kind": "unknown", "start": local_dt(2026, 6, 15, 15),
        "end": local_dt(2026, 6, 15, 16), "probability": 60, "expected_amount": 0.4,
        "amount_unit": "mm", "temperature": 10.0,
    }
    unknown_text = format_precip_alert(unknown_event, "Toshkent", "metric", stage="0", now=NOW)
    assert "Yog‘ingarchilik turi aniq emas" in unknown_text
    assert "boshlanishiga yaqin" in unknown_text


def test_hazard_alert_format_contains_recommendation():
    forecast = sample_forecast()
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    thunder = next(h for h in hazards if h["hazard_type"] == "thunderstorm")
    text = format_hazard_alert(thunder, "Toshkent", "metric", now=NOW)
    assert "Momaqaldiroq" in text
    assert "Toshkent" in text
    assert "Tavsiya" in text
    assert "Meteora AI" in text


def test_air_quality_formats_and_alert():
    good = format_air_quality(sample_air(42), "Toshkent", "metric")
    assert "HAVO SIFATI — TOSHKENT" in good
    assert "Yaxshi" in good
    assert "AQI" in good
    assert "42" in good

    unhealthy = AirQualityService.parse(make_air_raw(180, pm2_5=120.0, pm10=160.0))
    alert = format_air_quality_alert(unhealthy, "Toshkent", 151)
    assert "HAVO SIFATI OGOHLANTIRISHI" in alert
    assert "180" in alert
    assert "Zararli" in alert
    assert "151" in alert


def test_alerts_overview_separates_rain_snow_and_hazards():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    text = format_alerts_overview(forecast, "Toshkent", "metric", events, hazards, now=NOW)
    assert "OB-HAVO OGOHLANTIRISHLARI — TOSHKENT" in text
    assert "🌧 <b>Yomg‘ir</b>" in text
    assert "❄️ <b>Qor</b>" in text
    assert "Momaqaldiroq" in text
    assert "Kuchli shamol" in text


def test_alerts_overview_when_calm():
    calm = make_forecast(NOW, days=2)
    text = format_alerts_overview(calm, "Toshkent", "metric", [], [], now=NOW)
    assert "muhim ob-havo ogohlantirishlari aniqlanmadi" in text


def test_daily_and_evening_reports():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    air = sample_air()

    daily = format_daily_report(forecast, "Toshkent", "metric", air, events, hazards, now=NOW)
    assert "KUNLIK OB-HAVO HISOBOTI — TOSHKENT" in daily
    assert "15-iyun" in daily
    assert "Yomg‘ir ehtimoli: <b>70%</b>" in daily
    assert "Qor ehtimoli: 0%" in daily
    assert "Muhim ogohlantirishlar" in daily
    assert "Yomg‘ir: 14:00 – 16:00" in daily
    assert "Qor: 20:00 – 22:00" in daily

    evening = format_evening_report(forecast, "Toshkent", "metric", air, events, hazards, now=NOW)
    assert "ERTANGI KUN UCHUN OB-HAVO — TOSHKENT" in evening
    assert "16-iyun" in evening
    assert "Ertangi muhim ogohlantirishlar" in evening
    assert "Momaqaldiroq" in evening

    # Ertaga yomg‘ir ham, qor ham kutilmasa, hisobot buni ochiq aytadi.
    dry = make_forecast(NOW, days=3)
    dry_evening = format_evening_report(dry, "Toshkent", "metric", None, [], [], now=NOW)
    assert "Yomg‘ir ehtimoli: 0%" in dry_evening
    assert "Qor ehtimoli: 0%" in dry_evening
    assert "hozircha kutilmaydi" in dry_evening


def test_sun_times_format():
    text = format_sun_times(sample_forecast(), "Toshkent", now=NOW)
    assert "QUYOSH CHIQISHI VA BOTISHI — TOSHKENT" in text
    assert "04:50" in text
    assert "19:30" in text
    assert "Bugun" in text and "Ertaga" in text


def test_build_ai_context_uses_only_real_values():
    forecast = sample_forecast()
    events = build_precipitation_events(forecast, now=to_utc(NOW))
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    context = build_ai_context(forecast, "Toshkent", "metric", sample_air(), events, hazards, now=NOW)
    assert "Shahar: Toshkent" in context
    assert "HOZIRGI OB-HAVO" in context
    assert "+24°C" in context
    assert "Yomg‘ir" in context
    assert "Qor" in context
    assert "Momaqaldiroq" in context
    assert "AQI" in context
