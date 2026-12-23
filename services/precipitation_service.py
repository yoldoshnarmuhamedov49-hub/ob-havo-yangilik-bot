"""Yog‘ingarchilikni aniqlash va tahlil qilish (yomg‘ir, qor, aralash, muzli).

Bu modul tarmoqqa chiqmaydi: faqat Open-Meteo prognoz ma’lumotlarini tahlil qiladi.
Shu sababli uni unit-testlar bilan to‘liq tekshirish mumkin.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from services.forecast_parser import daily_rows, forecast_now, hourly_rows
from utils.constants import (
    DRIZZLE_CODES,
    EVENT_TYPE_LABELS,
    FOG_CODES,
    FREEZING_CODES,
    HAZARD_META,
    PRECIP_KINDS,
    RAIN_CODES,
    SHOWER_CODES,
    SNOW_CODES,
    SNOW_SHOWER_CODES,
    THUNDER_CODES,
)
from utils.helpers import to_float, to_int
from utils.time_utils import iso_utc

DEFAULT_HEAVY_RAIN_MM = 7.5
DEFAULT_HEAVY_SNOW_CM = 3.0

DEFAULT_ALERT_THRESHOLDS: dict[str, Any] = {
    "rain_probability_threshold": 50,
    "rain_amount_threshold": 0.1,
    "heavy_rain_threshold_mm": DEFAULT_HEAVY_RAIN_MM,
    "snow_probability_threshold": 45,
    "snow_amount_threshold": 0.1,
    "heavy_snow_threshold_cm": DEFAULT_HEAVY_SNOW_CM,
    "wind_alert_threshold_kmh": 45.0,
    "wind_gust_threshold_kmh": 60.0,
    "fog_visibility_threshold_m": 1000,
    "freeze_temp_threshold_c": 0.0,
    "heat_threshold_c": 38.0,
    "cold_threshold_c": -15.0,
    "temp_change_threshold_c": 8.0,
}


def _amount_evidence(row: dict[str, Any]) -> tuple[float, float, float]:
    rain_mm = (to_float(row.get("rain"), 0.0) or 0.0) + (to_float(row.get("showers"), 0.0) or 0.0)
    snow_cm = to_float(row.get("snowfall"), 0.0) or 0.0
    total_mm = to_float(row.get("precipitation"), 0.0) or 0.0
    return rain_mm, snow_cm, total_mm


def classify_precipitation_hour(
    row: dict[str, Any],
    heavy_rain_mm: float = DEFAULT_HEAVY_RAIN_MM,
    heavy_snow_cm: float = DEFAULT_HEAVY_SNOW_CM,
) -> tuple[str | None, str | None]:
    """Bir soatlik ma’lumotdan yog‘ingarchilik turini aniqlaydi.

    Qaytaradi: (event_type, kind). event_type:
      'rain' | 'snow' | 'mixed' | 'freezing_rain' | 'unknown' | None

    Muhim: haroratning o‘zi qor yoki muzli yog‘ingarchilikni tasdiqlamaydi.
    Qor faqat API ning qor kodlari yoki snowfall ko‘rsatkichi bo‘yicha aniqlanadi.
    Muzli yog‘ingarchilik faqat API ning maxsus muzlash kodlari (56,57,66,67)
    bo‘yicha aniqlanadi. Aralash tur API bir vaqtning o‘zida yomg‘ir va qor
    signallarini bersa qaytariladi.
    """
    code = to_int(row.get("weather_code"), 0) or 0
    probability = to_int(row.get("precipitation_probability"), 0) or 0
    rain_mm, snow_cm, total_mm = _amount_evidence(row)
    rain_signal = rain_mm >= 0.05
    snow_signal = snow_cm >= 0.05

    # 1. API aniq muzli yog‘ingarchilik kodini bergan bo‘lsa
    if code in FREEZING_CODES:
        return "freezing_rain", "freezing_rain"

    # 2. Bir vaqtning o‘zida yomg‘ir va qor miqdori ko‘rsatilgan bo‘lsa — aralash
    if rain_signal and snow_signal:
        return "mixed", "mixed"

    # 3. Qor kodlari
    if code in SNOW_CODES:
        if rain_mm >= 0.1:  # qor kodi bilan birga sezilarli yomg‘ir miqdori ham bor
            return "mixed", "mixed"
        if code in (75, 86) or snow_cm >= heavy_snow_cm:
            return "snow", "heavy_snow"
        if code in SNOW_SHOWER_CODES:
            return "snow", "snow_showers"
        return "snow", "snow"

    # 4. Yomg‘ir kodlari
    if code in RAIN_CODES:
        if snow_cm >= 0.1:  # yomg‘ir kodi bilan birga sezilarli qor miqdori ham bor
            return "mixed", "mixed"
        if code in DRIZZLE_CODES:
            return "rain", "drizzle"
        if code == 82:
            return "rain", "heavy_showers"
        if code == 65:
            return "rain", "heavy_rain"
        if code in SHOWER_CODES:
            if rain_mm >= heavy_rain_mm:
                return "rain", "heavy_showers"
            return "rain", "showers"
        if rain_mm >= heavy_rain_mm:
            return "rain", "heavy_rain"
        return "rain", "rain"

    # 5. Kod turini aniqlamadi, lekin miqdor ko‘rsatkichlari bor
    if snow_signal:
        if snow_cm >= heavy_snow_cm:
            return "snow", "heavy_snow"
        return "snow", "snow"
    if rain_signal:
        showers_mm = to_float(row.get("showers"), 0.0) or 0.0
        if rain_mm >= heavy_rain_mm:
            return "rain", ("heavy_showers" if showers_mm >= 0.05 else "heavy_rain")
        if showers_mm >= 0.05:
            return "rain", "showers"
        return "rain", "rain"

    # 6. Kod noma’lum yoki yog‘ingarchilikni bildirmaydi, ammo yog‘in miqdori bor
    if (total_mm >= 0.1 or snow_cm >= 0.1) and probability >= 20:
        return "unknown", "unknown"

    return None, None


def _event_kind(category: str, hour_kinds: list[str], hours_data: list[dict[str, Any]]) -> str:
    if category == "rain":
        if any(k == "heavy_rain" for k in hour_kinds):
            return "heavy_rain"
        if any(k == "heavy_showers" for k in hour_kinds):
            return "heavy_showers"
        if any(k == "rain" for k in hour_kinds):
            return "rain"
        if any(k == "showers" for k in hour_kinds):
            return "showers"
        return "drizzle"
    if category == "snow":
        if any(k == "heavy_snow" for k in hour_kinds):
            return "heavy_snow"
        if any(k == "snow" for k in hour_kinds):
            return "snow"
        if any(k == "snow_showers" for k in hour_kinds):
            return "snow_showers"
        return "snow"
    if category == "mixed":
        return "mixed"
    if category == "freezing_rain":
        return "freezing_rain"
    return "unknown"


def _finalize_event(category: str, raw_rows: list[dict[str, Any]], hour_info: list[dict[str, Any]]) -> dict[str, Any]:
    start: datetime = raw_rows[0]["time"]
    end: datetime = raw_rows[-1]["time"] + timedelta(hours=1)
    hour_kinds = [info["kind"] for info in hour_info]
    kind = _event_kind(category, hour_kinds, raw_rows)
    rain_total = sum(info["rain_mm"] for info in hour_info)
    showers_total = sum(info["showers_mm"] for info in hour_info)
    snow_total = sum(info["snow_cm"] for info in hour_info)
    precip_total = sum(info["precip_mm"] for info in hour_info)
    probability = max((info["probability"] for info in hour_info), default=0)

    if category == "rain":
        amount = rain_total
        unit = "mm"
    elif category == "snow":
        amount = snow_total
        unit = "cm"
    elif category == "mixed":
        amount = precip_total if precip_total > 0 else rain_total
        unit = "mm"
    elif category == "freezing_rain":
        amount = rain_total if rain_total > 0 else precip_total
        unit = "mm"
    else:
        amount = precip_total if precip_total > 0 else snow_total
        unit = "mm"

    temps = [row.get("temperature") for row in raw_rows if row.get("temperature") is not None]
    avg_temp = round(sum(temps) / len(temps), 1) if temps else None
    peak_hour_row = max(raw_rows, key=lambda r: to_int(r.get("precipitation_probability"), 0) or 0)
    label = PRECIP_KINDS[kind]["label"]
    severity = "high" if kind in ("heavy_rain", "heavy_snow", "heavy_showers") else (
        "medium" if category in ("mixed", "freezing_rain", "unknown") else "normal"
    )
    metadata = {
        "kind": kind,
        "label": label,
        "category_label": EVENT_TYPE_LABELS.get(category, EVENT_TYPE_LABELS["unknown"]),
        "severity": severity,
        "hours_count": len(raw_rows),
        "rain_mm": round(rain_total, 2),
        "showers_mm": round(showers_total, 2),
        "snow_cm": round(snow_total, 2),
        "precipitation_mm": round(precip_total, 2),
        "peak_hour": peak_hour_row["time"].isoformat(),
        "temp_avg": avg_temp,
        "temp_min": min(temps) if temps else None,
        "temp_max": max(temps) if temps else None,
        "hours": hour_info,
    }
    return {
        "event_type": category,
        "kind": kind,
        "label": label,
        "start": start,
        "end": end,
        "probability": int(probability),
        "expected_amount": round(float(amount), 2),
        "amount_unit": unit,
        "temperature": avg_temp,
        "severity": severity,
        "hours_count": len(raw_rows),
        "metadata": metadata,
    }


def build_precipitation_events(
    data: dict[str, Any],
    now: datetime | None = None,
    heavy_rain_mm: float = DEFAULT_HEAVY_RAIN_MM,
    heavy_snow_cm: float = DEFAULT_HEAVY_SNOW_CM,
    min_probability: int = 20,
    min_amount: float = 0.1,
    horizon_hours: int = 72,
) -> list[dict[str, Any]]:
    """Soatlik prognozdan uzluksiz yog‘ingarchilik hodisalarini ajratadi.

    Hodisalar yomg‘ir, qor, aralash va muzli turlar bo‘yicha alohida qaytariladi.
    Kam ahamiyatli (ehtimoli va miqdori juda past) soatlar hodisaga qo‘shilmaydi.
    """
    now_local = forecast_now(data, now)
    floor_now = now_local.replace(minute=0, second=0, microsecond=0)
    horizon_end = floor_now + timedelta(hours=horizon_hours)
    rows = [
        row for row in hourly_rows(data)
        if row["time"] + timedelta(hours=1) > now_local and row["time"] <= horizon_end
    ]

    events: list[dict[str, Any]] = []
    current_category: str | None = None
    current_raw: list[dict[str, Any]] = []
    current_info: list[dict[str, Any]] = []
    last_time: datetime | None = None

    def finalize() -> None:
        nonlocal current_category, current_raw, current_info, last_time
        if current_category and current_raw:
            event = _finalize_event(current_category, current_raw, current_info)
            significant = (
                event["probability"] >= min_probability
                or event["expected_amount"] >= min_amount
            )
            if significant:
                events.append(event)
        current_category = None
        current_raw = []
        current_info = []
        last_time = None

    for row in rows:
        category, kind = classify_precipitation_hour(row, heavy_rain_mm, heavy_snow_cm)
        row_time: datetime = row["time"]
        if category is None:
            # Bitta quruq soat uzilishiga yo‘l beramiz; 2 soatdan ko‘p bo‘lsa hodisani yopamiz.
            if current_raw and last_time is not None and row_time - last_time > timedelta(hours=1.5):
                finalize()
            continue

        if current_raw and current_category == category and last_time is not None and row_time - last_time <= timedelta(hours=2):
            current_raw.append(row)
            current_info.append(_hour_info(row, kind))
            last_time = row_time
            continue

        # Tur o‘zgardi yoki oldingi hodisa juda uzoqda qoldi
        finalize()
        current_category = category
        current_raw = [row]
        current_info = [_hour_info(row, kind)]
        last_time = row_time

    finalize()
    events.sort(key=lambda e: e["start"])
    return events


def _hour_info(row: dict[str, Any], kind: str) -> dict[str, Any]:
    rain_mm = (to_float(row.get("rain"), 0.0) or 0.0) + (to_float(row.get("showers"), 0.0) or 0.0)
    snow_cm = to_float(row.get("snowfall"), 0.0) or 0.0
    precip_mm = to_float(row.get("precipitation"), 0.0) or 0.0
    return {
        "time": row["time"].isoformat(),
        "probability": to_int(row.get("precipitation_probability"), 0) or 0,
        "precip_mm": round(precip_mm, 2),
        "rain_mm": round(rain_mm, 2),
        "showers_mm": round(to_float(row.get("showers"), 0.0) or 0.0, 2),
        "snow_cm": round(snow_cm, 2),
        "temperature": row.get("temperature"),
        "weather_code": to_int(row.get("weather_code"), 0) or 0,
        "kind": kind,
    }


def events_by_type(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event["event_type"] == event_type]


def daily_precipitation_summary(data: dict[str, Any], now: datetime | None = None) -> list[dict[str, Any]]:
    """Har bir kun uchun API ning kunlik yog‘in ko‘rsatkichlarini qaytaradi.

    Qor/yomg‘ir ehtimoli faqat API kunlik ko‘rsatkichi va yog‘in turi signali
    mavjud bo‘lganda ko‘rsatiladi. Harorat bo‘yicha taxmin qilinmaydi.
    """
    now_local = forecast_now(data, now)
    result: list[dict[str, Any]] = []
    for row in daily_rows(data):
        rain_sum = float(row.get("rain_sum") or 0.0) + float(row.get("showers_sum") or 0.0)
        snow_sum = float(row.get("snowfall_sum") or 0.0)
        precip_sum = float(row.get("precipitation_sum") or 0.0)
        code = int(row.get("weather_code") or 0)
        prob = int(row.get("precipitation_probability_max") or 0)
        has_rain = rain_sum >= 0.05 or (code in RAIN_CODES and rain_sum > 0)
        has_snow = snow_sum >= 0.05 or code in SNOW_CODES
        if code in FREEZING_CODES:
            has_rain = True
        rain_probability = prob if has_rain else 0
        snow_probability = prob if has_snow else None
        if has_rain and has_snow:
            rain_probability = prob
            snow_probability = prob
        result.append({
            "date": row["date"],
            "weather_code": code,
            "temp_max": row.get("temp_max"),
            "temp_min": row.get("temp_min"),
            "rain_sum": round(rain_sum, 2),
            "snow_sum": round(snow_sum, 2),
            "precipitation_sum": round(precip_sum, 2),
            "precipitation_probability_max": prob,
            "rain_probability": rain_probability,
            "snow_probability": snow_probability,
            "has_rain_signal": has_rain,
            "has_snow_signal": has_snow,
            "wind_speed_max": row.get("wind_speed_max"),
            "wind_gusts_max": row.get("wind_gusts_max"),
            "wind_direction_dominant": row.get("wind_direction_dominant"),
            "uv_index_max": row.get("uv_index_max"),
            "is_today": row["date"] == now_local.date().isoformat(),
            "is_tomorrow": row["date"] == (now_local.date() + timedelta(days=1)).isoformat(),
        })
    return result


# ---------------------------------------------------------------------------
# BOSHQA XAVFLI HODISALAR
# ---------------------------------------------------------------------------
def _group_ranges(rows: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    last_time: datetime | None = None
    for row in rows:
        if predicate(row):
            if current and last_time is not None and row["time"] - last_time > timedelta(hours=1):
                groups.append(current)
                current = []
            current.append(row)
            last_time = row["time"]
        else:
            if current:
                groups.append(current)
                current = []
                last_time = None
    if current:
        groups.append(current)
    return groups


def _thresholds(settings: dict[str, Any] | None) -> dict[str, Any]:
    result = dict(DEFAULT_ALERT_THRESHOLDS)
    if settings:
        for key in result:
            if key in settings and settings[key] is not None:
                try:
                    result[key] = float(settings[key]) if isinstance(result[key], float) else int(float(settings[key]))
                except (TypeError, ValueError):
                    pass
    return result


def detect_hazards(
    data: dict[str, Any],
    now: datetime | None = None,
    settings: dict[str, Any] | None = None,
    horizon_hours: int = 48,
) -> list[dict[str, Any]]:
    """Momaqaldiroq, kuchli shamol, tuman, muzlash, issiq, sovuq va harorat o‘zgarishini aniqlaydi."""
    thresholds = _thresholds(settings)
    now_local = forecast_now(data, now)
    floor_now = now_local.replace(minute=0, second=0, microsecond=0)
    horizon_end = floor_now + timedelta(hours=horizon_hours)
    rows = [
        row for row in hourly_rows(data)
        if row["time"] + timedelta(hours=1) > now_local and row["time"] <= horizon_end
    ]
    hazards: list[dict[str, Any]] = []

    def add(hazard_type: str, group: list[dict[str, Any]], peak: float, details: dict[str, Any], severity: str = "moderate") -> None:
        meta = HAZARD_META[hazard_type]
        start = group[0]["time"]
        end = group[-1]["time"] + timedelta(hours=1)
        hazards.append({
            "hazard_type": hazard_type,
            "label": meta["label"],
            "start": start,
            "end": end,
            "peak": peak,
            "severity": severity,
            "details": details,
            "event_key": f"{hazard_type}:{start.strftime('%Y%m%d%H')}",
        })

    # 1. Momaqaldiroq
    for group in _group_ranges(rows, lambda r: int(r.get("weather_code") or 0) in THUNDER_CODES):
        codes = [int(r.get("weather_code") or 0) for r in group]
        peak_prob = max(int(r.get("precipitation_probability") or 0) for r in group)
        peak_wind = max((float(r.get("wind_gusts") or 0) for r in group), default=0.0)
        add("thunderstorm", group, peak_prob, {
            "probability": peak_prob,
            "max_code": max(codes),
            "hail": any(c in (96, 99) for c in codes),
            "max_gust": round(peak_wind, 1),
        }, "high" if any(c in (96, 99) for c in codes) else "moderate")

    # 2. Kuchli shamol
    wind_limit = float(thresholds["wind_alert_threshold_kmh"])
    gust_limit = float(thresholds["wind_gust_threshold_kmh"])
    for group in _group_ranges(rows, lambda r: (r.get("wind_speed") or 0) >= wind_limit or (r.get("wind_gusts") or 0) >= gust_limit):
        max_wind = max((float(r.get("wind_speed") or 0) for r in group), default=0.0)
        max_gust = max((float(r.get("wind_gusts") or 0) for r in group), default=0.0)
        peak_row = max(group, key=lambda r: max(float(r.get("wind_speed") or 0), float(r.get("wind_gusts") or 0)))
        add("wind", group, round(max(max_wind, max_gust), 1), {
            "max_wind": round(max_wind, 1),
            "max_gust": round(max_gust, 1),
            "direction": peak_row.get("wind_direction"),
            "threshold": wind_limit,
            "gust_threshold": gust_limit,
        }, "high" if (max_gust >= gust_limit * 1.25 or max_wind >= wind_limit * 1.3) else "moderate")

    # 3. Tuman
    visibility_limit = float(thresholds["fog_visibility_threshold_m"])
    for group in _group_ranges(rows, lambda r: int(r.get("weather_code") or 0) in FOG_CODES or (
        r.get("visibility") is not None and float(r["visibility"]) < visibility_limit
    )):
        vis_values = [float(r["visibility"]) for r in group if r.get("visibility") is not None]
        min_vis = min(vis_values) if vis_values else None
        add("fog", group, min_vis if min_vis is not None else float(thresholds["fog_visibility_threshold_m"]), {
            "min_visibility_m": min_vis,
            "weather_codes": sorted({int(r.get("weather_code") or 0) for r in group}),
        }, "moderate")

    # 4. Muzlash xavfi (qattiq sovuq emas, balki muzlash mumkin bo‘lgan yog‘in)
    freeze_limit = float(thresholds["freeze_temp_threshold_c"])
    def freezing_risk(r: dict[str, Any]) -> bool:
        temp = r.get("temperature")
        if temp is None or float(temp) > freeze_limit:
            return False
        code = int(r.get("weather_code") or 0)
        rain_mm, snow_cm, _ = _amount_evidence(r)
        liquid = rain_mm >= 0.05
        return bool(
            code in FREEZING_CODES
            or (liquid and code not in SNOW_CODES)
            or (code in RAIN_CODES and int(r.get("precipitation_probability") or 0) >= 40)
        )
    for group in _group_ranges(rows, freezing_risk):
        min_temp = min(float(r.get("temperature")) for r in group if r.get("temperature") is not None)
        max_prob = max(int(r.get("precipitation_probability") or 0) for r in group)
        rain_total = sum(_amount_evidence(r)[0] for r in group)
        add("freeze", group, round(min_temp, 1), {
            "min_temp": round(min_temp, 1),
            "probability": max_prob,
            "rain_mm": round(rain_total, 2),
        }, "high" if max_prob >= 70 else "moderate")

    # 5. Haddan tashqari issiq
    heat_limit = float(thresholds["heat_threshold_c"])
    def hot(r: dict[str, Any]) -> bool:
        temp = r.get("temperature")
        feels = r.get("apparent_temperature")
        return bool((temp is not None and float(temp) >= heat_limit) or (feels is not None and float(feels) >= heat_limit + 2))
    for group in _group_ranges(rows, hot):
        max_temp = max(float(r.get("temperature")) for r in group if r.get("temperature") is not None)
        feels_vals = [float(r["apparent_temperature"]) for r in group if r.get("apparent_temperature") is not None]
        max_feels = max(feels_vals) if feels_vals else None
        add("heat", group, round(max_temp, 1), {
            "max_temp": round(max_temp, 1),
            "max_feels": round(max_feels, 1) if max_feels is not None else None,
            "threshold": heat_limit,
        }, "high" if max_temp >= heat_limit + 4 else "moderate")

    # 6. Juda sovuq
    cold_limit = float(thresholds["cold_threshold_c"])
    def very_cold(r: dict[str, Any]) -> bool:
        temp = r.get("temperature")
        feels = r.get("apparent_temperature")
        return bool((temp is not None and float(temp) <= cold_limit) or (feels is not None and float(feels) <= cold_limit - 3))
    for group in _group_ranges(rows, very_cold):
        min_temp = min(float(r.get("temperature")) for r in group if r.get("temperature") is not None)
        feels_vals = [float(r["apparent_temperature"]) for r in group if r.get("apparent_temperature") is not None]
        min_feels = min(feels_vals) if feels_vals else None
        add("cold", group, round(min_temp, 1), {
            "min_temp": round(min_temp, 1),
            "min_feels": round(min_feels, 1) if min_feels is not None else None,
            "threshold": cold_limit,
        }, "high" if min_temp <= cold_limit - 5 else "moderate")

    # 7. Haroratning keskin o‘zgarishi (3 soat ichida)
    change_limit = float(thresholds["temp_change_threshold_c"])
    if len(rows) >= 4 and change_limit > 0:
        i = 0
        while i <= len(rows) - 4:
            t0 = rows[i].get("temperature")
            t3 = rows[i + 3].get("temperature")
            if t0 is None or t3 is None:
                i += 1
                continue
            change = float(t3) - float(t0)
            if abs(change) >= change_limit:
                window_start = rows[i]["time"]
                window_end = rows[i + 3]["time"] + timedelta(hours=1)
                group = rows[i:i + 4]
                hazards.append({
                    "hazard_type": "temp_change",
                    "label": HAZARD_META["temp_change"]["label"],
                    "start": window_start,
                    "end": window_end,
                    "peak": round(abs(change), 1),
                    "severity": "high" if abs(change) >= change_limit * 1.5 else "moderate",
                    "details": {
                        "from_temp": round(float(t0), 1),
                        "to_temp": round(float(t3), 1),
                        "change": round(change, 1),
                        "hours": 3,
                        "direction": "warming" if change > 0 else "cooling",
                    },
                    "event_key": f"temp_change:{window_start.strftime('%Y%m%d%H')}",
                })
                # Bir-biga yaqin oynalarni birlashtirmaslik uchun 3 soat oldinga suramiz
                i += 3
            else:
                i += 1

    hazards.sort(key=lambda h: (h["start"], h["hazard_type"]))
    return hazards


def current_precipitation_type(row: dict[str, Any]) -> dict[str, Any]:
    """Joriy soatdagi yog‘in turi haqida qisqa ma’lumot."""
    category, kind = classify_precipitation_hour(row)
    if category is None or kind is None:
        return {"type": None, "label": "Yog‘ingarchilik kuzatilmayapti", "kind": None}
    return {"type": category, "kind": kind, "label": PRECIP_KINDS[kind]["label"]}
