"""Inline klaviaturalar: shahar tanlash, sozlamalar, yangiliklar."""
from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils.constants import NEWS_CATEGORIES, USER_TOGGLE_LABELS, parse_bool


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def home_row() -> list[InlineKeyboardButton]:
    return [_btn("🏠 Asosiy menyu", "ui:home")]


def city_list_keyboard(cities: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for idx, city in enumerate(cities):
        pair.append(_btn(f"📍 {city['name']}", f"city:set:{idx}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([_btn("🔍 Boshqa shahar nomini yozish", "city:search")])
    rows.append(home_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def city_search_keyboard(results: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx, city in enumerate(results):
        label = str(city.get("name") or "Shahar")
        country = str(city.get("country") or "").strip()
        if country and country.lower() not in label.lower():
            label = f"{label}, {country}"
        rows.append([_btn(f"📍 {label[:55]}", f"city:geo:{idx}")])
    rows.append([_btn("🔍 Boshqa shahar nomini yozish", "city:search"), _btn("🏠 Asosiy menyu", "ui:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def settings_inline(settings: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    def toggle(key: str) -> InlineKeyboardButton:
        enabled = bool(parse_bool(settings.get(key, 0)))
        mark = "✅" if enabled else "❌"
        return _btn(f"{mark} {USER_TOGGLE_LABELS.get(key, key)}", f"set:toggle:{key}")

    rows.append([toggle("notify_enabled")])
    toggle_pairs = [
        ("rain_alerts", "snow_alerts"),
        ("mixed_alerts", "thunderstorm_alerts"),
        ("wind_alerts", "fog_alerts"),
        ("freeze_alerts", "heat_alerts"),
        ("cold_alerts", "air_quality_alerts"),
        ("daily_report", "evening_report"),
        ("news_alerts", None),
    ]
    for first, second in toggle_pairs:
        row = [toggle(first)]
        if second:
            row.append(toggle(second))
        rows.append(row)

    daily_time = settings.get("daily_time") or "07:00"
    evening_time = settings.get("evening_time") or "20:00"
    rows.append([_btn(f"🕒 Kunlik hisobot vaqti: {daily_time}", "set:time:daily")])
    rows.append([_btn(f"🌙 Kechki hisobot vaqti: {evening_time}", "set:time:evening")])

    units = str(settings.get("units") or "metric")
    metric_mark = "✅ " if units == "metric" else ""
    imperial_mark = "✅ " if units == "imperial" else ""
    rows.append([
        _btn(f"{metric_mark}📏 Metrik (°C, km/soat)", "set:units:metric"),
        _btn(f"{imperial_mark}📏 Imperial (°F, milya/soat)", "set:units:imperial"),
    ])
    rows.append([_btn("📍 Shaharni almashtirish", "set:city")])
    rows.append([_btn("🏠 Asosiy menyu", "ui:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def forecast_days_keyboard(active_days: int = 7) -> InlineKeyboardMarkup:
    row: list[InlineKeyboardButton] = []
    for days, label in ((3, "3 kunlik"), (7, "7 kunlik"), (14, "14 kunlik")):
        prefix = "✅ " if days == active_days else ""
        row.append(_btn(f"{prefix}{label}", f"fc:days:{days}"))
    return InlineKeyboardMarkup(inline_keyboard=[row])


def news_categories_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for key, label in NEWS_CATEGORIES.items():
        pair.append(_btn(label, f"news:cat:{key}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([_btn("🔄 Yangiliklarni yangilash", "news:refresh"), _btn("🏠 Asosiy menyu", "ui:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ai_chat_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn("❌ Suhbatni tugatish", "ai:stop"), _btn("🏠 Asosiy menyu", "ui:home")]]
    )


def cancel_inline_keyboard(cancel_data: str = "fsm:cancel") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("❌ Bekor qilish", cancel_data)]])
