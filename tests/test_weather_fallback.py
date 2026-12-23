"""Open-Meteo 429/xato holatida MET Norway jonli zaxira API va MyMemory tanaffus testlari."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from config import Settings
from services.api_client import ApiError
from services.translator import Translator
from services.weather_service import (
    WeatherService,
    _convert_met_no_to_open_meteo,
    map_met_symbol,
)
from utils.weather_text import format_current_weather


def _sample_met_no_payload() -> dict:
    return {
        "properties": {
            "timeseries": [
                {
                    "time": "2026-12-23T14:00:00Z",
                    "data": {
                        "instant": {
                            "details": {
                                "air_temperature": -6.0,
                                "apparent_air_temperature": -9.1,
                                "relative_humidity": 53.5,
                                "wind_speed": 2.0,
                                "wind_from_direction": 350.0,
                                "air_pressure_at_sea_level": 1039.7,
                                "cloud_area_fraction": 10.0,
                            }
                        },
                        "next_1_hours": {
                            "summary": {"symbol_code": "clearsky_night"},
                            "details": {"precipitation_amount": 0.0},
                        },
                    },
                },
                {
                    "time": "2026-12-23T15:00:00Z",
                    "data": {
                        "instant": {
                            "details": {
                                "air_temperature": -2.0,
                                "relative_humidity": 80.0,
                                "wind_speed": 3.0,
                                "wind_from_direction": 180.0,
                                "air_pressure_at_sea_level": 1020.0,
                                "cloud_area_fraction": 95.0,
                            }
                        },
                        "next_1_hours": {
                            "summary": {"symbol_code": "sleet"},
                            "details": {"precipitation_amount": 1.6},
                        },
                    },
                },
            ]
        }
    }


def test_map_met_symbol_distinguishes_rain_snow_sleet():
    assert map_met_symbol("clearsky_day") == (0, "clear", 1)
    assert map_met_symbol("lightrain_night") == (61, "rain", 0)
    assert map_met_symbol("heavyrainshowers_day") == (82, "showers", 1)
    assert map_met_symbol("snow") == (73, "snow", None)
    assert map_met_symbol("heavysnow_night") == (75, "snow", 0)
    assert map_met_symbol("sleet") == (63, "mixed", None)
    assert map_met_symbol("rainandthunder") == (95, "thunder", None)
    assert map_met_symbol("fog") == (45, "fog", None)


def test_convert_met_no_schema_and_source_attribution():
    converted = _convert_met_no_to_open_meteo(
        _sample_met_no_payload(),
        "Asia/Tashkent",
        sun_by_date={"2026-12-23": ("2026-12-23T07:46", "2026-12-23T16:57")},
    )
    assert converted["timezone"] == "Asia/Tashkent"
    assert converted["current"]["temperature_2m"] == -6.0
    assert converted["current"]["wind_speed_10m"] == 7.2
    assert converted["hourly"]["rain"][1] == 0.8
    assert converted["hourly"]["snowfall"][1] == 0.8
    assert converted["daily"]["sunrise"][0] == "2026-12-23T07:46"
    assert converted["_meta"]["provider"] == "MET Norway"

    text = format_current_weather(converted, "Toshkent", "metric")
    assert "MET Norway" in text
    assert "-6" in text
    assert "07:46" in text


async def test_weather_service_falls_back_to_met_no_on_429_and_uses_cooldown(tmp_path):
    settings = Settings(
        bot_token="123456789:AAH_test_token_abcdefghij",
        admin_ids=(1,),
        data_dir=tmp_path / "data",
        env="test",
    )
    api = MagicMock()
    calls: list[str] = []

    async def fake_get_json(service, url, **kwargs):
        calls.append(service)
        if service == "weather":
            raise ApiError("HTTP 429", "weather", 429)
        if service == "met_no":
            return _sample_met_no_payload()
        if service == "met_no_sun":
            return {"properties": {"sunrise": {"time": "2026-12-23T07:46+05:00"}, "sunset": {"time": "2026-12-23T16:57+05:00"}}}
        raise AssertionError(service)

    api.get_json = AsyncMock(side_effect=fake_get_json)
    svc = WeatherService(settings, api)

    first = await svc.get_forecast(41.26, 69.21)
    assert first["_meta"]["provider"] == "MET Norway"
    assert calls[0] == "weather"
    assert "met_no" in calls

    calls.clear()
    second = await svc.get_forecast(41.26, 69.21)
    assert second["_meta"]["provider"] == "MET Norway"
    # Cooldown sababli Open-Meteo qayta chaqirilmasligi kerak
    assert "weather" not in calls
    assert "met_no" in calls


async def test_translator_mymemory_429_cooldown(repo, tmp_path):
    settings = Settings(
        bot_token="123456789:AAH_test_token_abcdefghij",
        admin_ids=(1,),
        data_dir=tmp_path / "data",
        env="test",
    )
    api = MagicMock()
    api.get_json = AsyncMock(side_effect=ApiError("HTTP 429", "translation", 429))
    translator = Translator(settings, api, repo)

    assert await translator._translate_mymemory("Hello world", "en") is None
    assert api.get_json.await_count == 1
    assert await translator._translate_mymemory("Second phrase", "en") is None
    assert api.get_json.await_count == 1
