"""Yog‘ingarchilikni aniqlash, hodisalarni ajratish va xavfli hodisalar testlari."""
from __future__ import annotations

from datetime import timedelta

from services.precipitation_service import (
    build_precipitation_events,
    classify_precipitation_hour,
    current_precipitation_type,
    daily_precipitation_summary,
    detect_hazards,
    events_by_type,
)
from tests.conftest import local_dt, make_forecast, make_rain_hour, make_snow_hour, to_utc

NOW = local_dt(2026, 6, 15, 12, 0)


# ---------------------------------------------------------------------------
# Bir soatlik tasniflash
# ---------------------------------------------------------------------------
def test_rain_code_classified_as_rain():
    assert classify_precipitation_hour(make_rain_hour(code=63)) == ("rain", "rain")


def test_drizzle_and_heavy_rain_kinds():
    drizzle = make_rain_hour(code=51, rain_mm=0.2, probability=60)
    assert classify_precipitation_hour(drizzle) == ("rain", "drizzle")

    heavy = make_rain_hour(code=65, rain_mm=8.0, probability=90)
    assert classify_precipitation_hour(heavy) == ("rain", "heavy_rain")

    showers = make_rain_hour(code=80, rain_mm=0.6, probability=70)
    assert classify_precipitation_hour(showers) == ("rain", "showers")


def test_snow_codes_classified_as_snow():
    snow = make_snow_hour(code=71, snow_cm=0.5)
    assert classify_precipitation_hour(snow) == ("snow", "snow")

    heavy_snow = make_snow_hour(code=73, snow_cm=3.5)
    assert classify_precipitation_hour(heavy_snow) == ("snow", "heavy_snow")

    snow_shower = make_snow_hour(code=85, snow_cm=0.2)
    assert classify_precipitation_hour(snow_shower) == ("snow", "snow_showers")


def test_cold_temperature_alone_never_creates_snow():
    # Harorat -8°C, lekin API yomg‘ir kodi va yomg‘ir miqdorini bergan — bu yomg‘ir.
    row = {"weather_code": 61, "precipitation_probability": 80, "precipitation": 1.0, "rain": 1.0,
           "showers": 0.0, "snowfall": 0.0, "temperature_2m": -8.0}
    assert classify_precipitation_hour(row) == ("rain", "rain")

    # Harorat sovuq, ammo hech qanday yog‘in signali yo‘q — hodisa yo‘q.
    dry_cold = {"weather_code": 3, "precipitation_probability": 10, "precipitation": 0.0, "rain": 0.0,
                "showers": 0.0, "snowfall": 0.0, "temperature_2m": -12.0}
    assert classify_precipitation_hour(dry_cold) == (None, None)


def test_cold_rain_code_without_amount_is_still_rain_not_snow():
    row = {"weather_code": 61, "precipitation_probability": 65, "precipitation": 0.0, "rain": 0.0,
           "showers": 0.0, "snowfall": 0.0, "temperature_2m": -2.0}
    assert classify_precipitation_hour(row) == ("rain", "rain")


def test_mixed_when_rain_and_snow_signals_together():
    row = {"weather_code": 61, "precipitation_probability": 70, "precipitation": 0.7, "rain": 0.4,
           "showers": 0.0, "snowfall": 0.3, "temperature_2m": 1.0}
    assert classify_precipitation_hour(row) == ("mixed", "mixed")


def test_freezing_codes_give_freezing_rain_even_with_cold_temp():
    for code in (56, 57, 66, 67):
        row = {"weather_code": code, "precipitation_probability": 70, "precipitation": 0.4, "rain": 0.3,
               "showers": 0.0, "snowfall": 0.0, "temperature_2m": -3.0}
        assert classify_precipitation_hour(row) == ("freezing_rain", "freezing_rain")


def test_unknown_type_when_only_amount_evidence_exists():
    row = {"weather_code": 0, "precipitation_probability": 60, "precipitation": 0.5, "rain": 0.0,
           "showers": 0.0, "snowfall": 0.0, "temperature_2m": -4.0}
    assert classify_precipitation_hour(row) == ("unknown", "unknown")


def test_trace_moisture_without_signals_is_ignored():
    row = {"weather_code": 1, "precipitation_probability": 5, "precipitation": 0.02, "rain": 0.0,
           "showers": 0.0, "snowfall": 0.0, "temperature_2m": 20.0}
    assert classify_precipitation_hour(row) == (None, None)


# ---------------------------------------------------------------------------
# Hodisalarni ajratish
# ---------------------------------------------------------------------------
def test_events_separate_rain_and_snow():
    hours = {14: make_rain_hour(rain_mm=1.0), 15: make_rain_hour(rain_mm=0.5),
             20: make_snow_hour(snow_cm=0.8), 21: make_snow_hour(snow_cm=0.4)}
    forecast = make_forecast(NOW, hour_overrides=hours, days=2)
    events = build_precipitation_events(forecast, now=to_utc(NOW))

    assert [e["event_type"] for e in events] == ["rain", "snow"]
    rain, snow = events
    assert rain["start"] == local_dt(2026, 6, 15, 14)
    assert rain["end"] == local_dt(2026, 6, 15, 16)
    assert rain["amount_unit"] == "mm"
    assert rain["expected_amount"] == 1.5
    assert rain["kind"] == "rain"

    assert snow["start"] == local_dt(2026, 6, 15, 20)
    assert snow["end"] == local_dt(2026, 6, 15, 22)
    assert snow["amount_unit"] == "cm"
    assert snow["expected_amount"] == 1.2
    assert snow["kind"] == "snow"
    assert events_by_type(events, "snow") == [snow]
    assert events_by_type(events, "rain") == [rain]


def test_events_merge_one_hour_gap_and_split_long_gap():
    # 14:00 va 16:00 orasida 1 soat bo‘shliq — bitta hodisa bo‘lib birlashadi.
    merged = make_forecast(
        NOW, days=2,
        hour_overrides={14: make_rain_hour(rain_mm=1.0), 16: make_rain_hour(rain_mm=2.0)},
    )
    events = build_precipitation_events(merged, now=to_utc(NOW))
    assert len(events) == 1
    assert events[0]["start"] == local_dt(2026, 6, 15, 14)
    assert events[0]["end"] == local_dt(2026, 6, 15, 17)
    assert events[0]["hours_count"] == 2

    # 14:00 va 19:00 orasida uzoq bo‘shliq — ikkita alohida hodisa.
    split = make_forecast(
        NOW, days=2,
        hour_overrides={14: make_rain_hour(rain_mm=1.0), 19: make_rain_hour(rain_mm=1.0)},
    )
    events = build_precipitation_events(split, now=to_utc(NOW))
    assert [e["start"] for e in events] == [local_dt(2026, 6, 15, 14), local_dt(2026, 6, 15, 19)]


def test_event_horizon_and_past_excluded():
    # 10:00 (o‘tgan) va 90-soat (72 soatlik ufqdan tashqarida) hisobga olinmaydi.
    forecast = make_forecast(
        NOW, days=5,
        hour_overrides={10: make_rain_hour(rain_mm=1.0), 12 + 80: make_rain_hour(rain_mm=1.0)},
    )
    events = build_precipitation_events(forecast, now=to_utc(NOW), horizon_hours=72)
    assert events == []


def test_low_probability_rain_is_not_an_event():
    hour = make_rain_hour(probability=5, rain_mm=0.02)
    forecast = make_forecast(NOW, days=1, hour_overrides={14: hour})
    assert build_precipitation_events(forecast, now=to_utc(NOW)) == []


def test_current_precipitation_type_labels():
    assert current_precipitation_type(make_snow_hour())["type"] == "snow"
    assert current_precipitation_type(make_rain_hour())["type"] == "rain"
    dry = current_precipitation_type({"weather_code": 0, "precipitation_probability": 0})
    assert dry["type"] is None
    assert "kuzatilmayapti" in dry["label"]


# ---------------------------------------------------------------------------
# Kunlik yog‘in xulosasi
# ---------------------------------------------------------------------------
def test_daily_precipitation_summary_separates_rain_and_snow():
    forecast = make_forecast(
        NOW, days=3,
        day_overrides={
            0: {"weather_code": 63, "rain_sum": 2.5, "precipitation_sum": 2.5, "precipitation_probability_max": 70},
            1: {"weather_code": 71, "snowfall_sum": 1.4, "precipitation_sum": 1.4, "precipitation_probability_max": 65},
            2: {"weather_code": 63, "rain_sum": 1.0, "snowfall_sum": 0.4, "precipitation_probability_max": 55},
        },
    )
    rows = daily_precipitation_summary(forecast, now=to_utc(NOW))
    assert len(rows) == 3

    rain_day, snow_day, both_day = rows
    assert rain_day["is_today"] is True
    assert rain_day["has_rain_signal"] is True and rain_day["has_snow_signal"] is False
    assert rain_day["rain_probability"] == 70
    assert rain_day["snow_probability"] is None

    assert snow_day["is_tomorrow"] is True
    assert snow_day["has_snow_signal"] is True and snow_day["has_rain_signal"] is False
    assert snow_day["snow_probability"] == 65
    assert snow_day["rain_probability"] == 0

    assert both_day["has_rain_signal"] and both_day["has_snow_signal"]
    assert both_day["rain_probability"] == 55 and both_day["snow_probability"] == 55


# ---------------------------------------------------------------------------
# Xavfli hodisalar
# ---------------------------------------------------------------------------
def _hazard_types(forecast, **kwargs) -> list[str]:
    return [h["hazard_type"] for h in detect_hazards(forecast, now=to_utc(NOW), **kwargs)]


def test_detect_thunderstorm_with_hail_severity():
    forecast = make_forecast(NOW, days=1, hour_overrides={13: {"weather_code": 96, "precipitation_probability": 80}})
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    thunder = [h for h in hazards if h["hazard_type"] == "thunderstorm"]
    assert len(thunder) == 1
    assert thunder[0]["severity"] == "high"
    assert thunder[0]["details"]["hail"] is True
    assert thunder[0]["event_key"] == "thunderstorm:2026061513"
    assert thunder[0]["start"] == local_dt(2026, 6, 15, 13)


def test_detect_strong_wind():
    forecast = make_forecast(
        NOW, days=1,
        hour_overrides={15: {"wind_speed_10m": 50.0, "wind_gusts_10m": 72.0}},
    )
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    wind = [h for h in hazards if h["hazard_type"] == "wind"]
    assert len(wind) == 1
    assert wind[0]["details"]["max_gust"] == 72.0
    assert wind[0]["severity"] == "moderate"


def test_detect_fog_by_code_or_visibility():
    forecast = make_forecast(
        NOW, days=1,
        hour_overrides={
            14: {"weather_code": 45, "visibility": 400.0},
            18: {"weather_code": 3, "visibility": 300.0},
        },
    )
    hazards = detect_hazards(forecast, now=to_utc(NOW))
    fog = [h for h in hazards if h["hazard_type"] == "fog"]
    assert [h["start"] for h in fog] == [local_dt(2026, 6, 15, 14), local_dt(2026, 6, 15, 18)]


def test_detect_freeze_heat_cold_and_temp_change():
    forecast = make_forecast(
        NOW, days=2,
        hour_overrides={
            13: {"weather_code": 66, "temperature_2m": -1.0, "apparent_temperature": -1.0,
                 "precipitation_probability": 75},
            15: {"temperature_2m": 40.0, "apparent_temperature": 42.0},
            22: {"temperature_2m": -20.0, "apparent_temperature": -24.0},
        },
    )
    hazards = detect_hazards(forecast, now=to_utc(NOW), horizon_hours=24)
    by_type = {}
    for hazard in hazards:
        by_type.setdefault(hazard["hazard_type"], []).append(hazard)

    assert "freeze" in by_type
    assert by_type["freeze"][0]["start"] == local_dt(2026, 6, 15, 13)
    assert "heat" in by_type
    assert by_type["heat"][0]["start"] == local_dt(2026, 6, 15, 15)
    assert "cold" in by_type
    assert by_type["cold"][0]["start"] == local_dt(2026, 6, 15, 22)
    # 22:00 sovuqdan keyin 6 soat ichida harorat keskin ko‘tarilib ketadi.
    assert "temp_change" in by_type


def test_detect_hazards_respects_custom_thresholds():
    forecast = make_forecast(NOW, days=1, hour_overrides={14: {"temperature_2m": 35.0}})
    assert "heat" not in _hazard_types(forecast)
    assert "heat" in _hazard_types(forecast, settings={"heat_threshold_c": 34.0})


def test_calm_weather_has_no_hazards():
    forecast = make_forecast(NOW, days=2)
    assert detect_hazards(forecast, now=to_utc(NOW)) == []
