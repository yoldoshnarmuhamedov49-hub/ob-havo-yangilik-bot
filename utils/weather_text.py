"""Foydalanuvchiga ko‘rinadigan barcha ob-havo matnlari (o‘zbek tilida, HTML)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from services.forecast_parser import current_row, daily_rows, forecast_now, hourly_rows
from services.precipitation_service import daily_precipitation_summary
from utils.constants import (
    EVENT_TYPE_LABELS,
    FOOTER_DISCLAIMER,
    HAZARD_META,
    PRECIP_KINDS,
    WMO_INFO,
)
from utils.helpers import (
    aqi_category,
    esc,
    fmt_num,
    fmt_percent,
    fmt_precip,
    fmt_pressure,
    fmt_snow,
    fmt_temp,
    fmt_visibility,
    fmt_wave_height,
    fmt_wind,
    weather_emoji,
    weather_info,
    wind_direction_label,
)
from utils.time_utils import (
    UZ_MONTHS,
    format_date_uz,
    format_short_date_uz,
    format_time,
    format_updated_time,
)


# ---------------------------------------------------------------------------
# UMUMIY YORDAMCHILAR
# ---------------------------------------------------------------------------
def _stale_notice(meta: dict[str, Any] | None) -> str:
    if meta and meta.get("stale"):
        return "⚠️ <i>API vaqtincha javob bermadi; ma’lumotlar eski keshdan ko‘rsatilmoqda.</i>\n\n"
    return ""


def _title(city_name: Any) -> str:
    return esc(str(city_name or "Shahar").upper())


def _safe_temp(value: Any, units: str) -> str:
    return fmt_temp(value, units)


def _daily_by_date(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["date"]: row for row in daily_rows(data)}


def _day_bounds(day: date, tzinfo: Any) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=tzinfo)
    return start, start + timedelta(days=1)


def _row_humidity_for_day(data: dict[str, Any], day: date) -> float | None:
    values = [row["humidity"] for row in hourly_rows(data) if row["time"].date() == day and row["humidity"] is not None]
    return round(sum(values) / len(values)) if values else None


def _format_event_time(dt: datetime, now_local: datetime) -> str:
    if dt.date() == now_local.date():
        return dt.strftime("%H:%M")
    if dt.date() == now_local.date() + timedelta(days=1):
        return f"ertaga, {dt.strftime('%H:%M')}"
    return f"{format_short_date_uz(dt.date())}, {dt.strftime('%H:%M')}"


def _window_text(start: datetime, end: datetime, now_local: datetime) -> str:
    return f"{_format_event_time(start, now_local)} – {_format_event_time(end, now_local)}"


def _format_amount(event: dict[str, Any], units: str) -> str:
    event_type = event.get("event_type")
    amount = event.get("expected_amount") or 0.0
    if event_type == "snow":
        return fmt_snow(amount, units)
    if event_type == "mixed":
        meta = event.get("metadata") or {}
        rain_mm = meta.get("rain_mm")
        snow_cm = meta.get("snow_cm")
        parts: list[str] = []
        if rain_mm:
            parts.append(f"{fmt_precip(rain_mm, units)} yomg‘ir")
        if snow_cm:
            parts.append(f"{fmt_snow(snow_cm, units)} qor")
        if parts:
            return " + ".join(parts)
        return fmt_precip(amount, units)
    return fmt_precip(amount, units)


def _probability_label(event_type: str) -> str:
    return {
        "rain": "Yomg‘ir ehtimoli",
        "snow": "Qor yog‘ishi ehtimoli",
        "mixed": "Yog‘ingarchilik ehtimoli",
        "freezing_rain": "Muzli yog‘in ehtimoli",
        "unknown": "Ehtimol",
    }.get(event_type, "Ehtimol")


def _event_lines(event: dict[str, Any], units: str, now_local: datetime, compact: bool = False) -> list[str]:
    event_type = event.get("event_type", "unknown")
    label = event.get("label") or EVENT_TYPE_LABELS.get(event_type, "Yog‘ingarchilik")
    emoji = {
        "rain": "🌧", "snow": "❄️", "mixed": "🌧❄️", "freezing_rain": "🧊", "unknown": "🌫",
    }.get(event_type, "🌧")
    window = _window_text(event["start"], event["end"], now_local)
    if compact:
        return [f"{emoji} <b>{esc(label)}</b>: {window}, ehtimol {fmt_percent(event.get('probability'))}, {_format_amount(event, units)}"]
    lines = [f"{emoji} <b>{esc(label)}</b>", f"   🕒 {window}"]
    if event.get("probability") is not None:
        lines.append(f"   📊 {_probability_label(event_type)}: {fmt_percent(event.get('probability'))}")
    lines.append(f"   💧 Kutilayotgan miqdor: {_format_amount(event, units)}")
    return lines


# ---------------------------------------------------------------------------
# HOZIRGI OB-HAVO
# ---------------------------------------------------------------------------
def format_current_weather(
    data: dict[str, Any],
    city_name: str,
    units: str = "metric",
    marine: dict[str, Any] | None = None,
    air: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    cur = current_row(data)
    desc, emoji = weather_info(cur.get("weather_code"), cur.get("is_day"))
    daily = daily_rows(data)
    today = next((d for d in daily if d["date"] == now_local.date().isoformat()), daily[0] if daily else {})
    hourly = hourly_rows(data)
    current_hour = cur["time"].replace(minute=0, second=0, microsecond=0)
    vis_row = next((r for r in hourly if r["time"] == current_hour), None)
    visibility = vis_row.get("visibility") if vis_row else None

    lines: list[str] = []
    lines.append(_stale_notice(data.get("_meta")).rstrip("\n"))
    if lines[0]:
        lines.append("")
    lines.append(f"<b>{emoji} {_title(city_name)} — HOZIRGI OB-HAVO</b>")
    lines.append("")
    lines.append(f"🌡 Harorat: <b>{fmt_temp(cur.get('temperature'), units)}</b>")
    lines.append(f"🤔 His qilinadi: {fmt_temp(cur.get('apparent_temperature'), units)}")
    lines.append(f"{emoji} Holat: {esc(desc)}")
    lines.append(f"💧 Namlik: {fmt_percent(cur.get('humidity'))}")
    lines.append(f"🌬 Shamol: {fmt_wind(cur.get('wind_speed'), units)}")
    lines.append(f"🧭 Shamol yo‘nalishi: {esc(wind_direction_label(cur.get('wind_direction')))} ({fmt_num(cur.get('wind_direction'), 0)}°)")
    lines.append(f"🔽 Atmosfera bosimi: {fmt_pressure(cur.get('pressure'))}")
    lines.append(f"☁️ Bulutlilik: {fmt_percent(cur.get('cloud_cover'))}")
    lines.append(f"👁 Ko‘rinish masofasi: {fmt_visibility(visibility, units)}")
    precip_text = fmt_precip(cur.get("precipitation"), units)
    if (cur.get("snowfall") or 0) >= 0.05:
        precip_text += f" (qor: {fmt_snow(cur.get('snowfall'), units)})"
    lines.append(f"🌧 Yog‘ingarchilik: {precip_text}")
    if (cur.get("wind_gusts") or 0) > 0:
        lines.append(f"💨 Shamol shiddati: {fmt_wind(cur.get('wind_gusts'), units)}")
    lines.append(f"🌅 Quyosh chiqishi: {format_time(today.get('sunrise'))}")
    lines.append(f"🌇 Quyosh botishi: {format_time(today.get('sunset'))}")

    if air:
        cat = aqi_category(air.get("aqi"))
        if cat:
            lines.append(f"🌬 Havo sifati: {cat['emoji']} {esc(cat['label'])} (AQI {cat['value']})")
        else:
            lines.append("🌬 Havo sifati: ma’lumot mavjud emas")

    # To‘lqinlar (dengiz sohillari uchun; quruqlikda API null qaytaradi)
    marine_cur = (marine or {}).get("current") or {}
    wave_height = marine_cur.get("wave_height")
    if wave_height is not None:
        wave_parts = [f"🌊 To‘lqin balandligi: {fmt_wave_height(wave_height, units)}"]
        if marine_cur.get("wave_direction") is not None:
            wave_parts.append(f"🧭 To‘lqin yo‘nalishi: {esc(wind_direction_label(marine_cur.get('wave_direction')))}")
        if marine_cur.get("wave_period") is not None:
            wave_parts.append(f"⏱ To‘lqin davri: {fmt_num(marine_cur.get('wave_period'), 0)} s")
        lines.extend(wave_parts)
    else:
        lines.append("🌊 To‘lqinlar: bu hudud uchun ma’lumot mavjud emas (quruqlik yoki API to‘lqin qayd etmaydi)")

    lines.append("")
    lines.append(f"🕒 Yangilangan vaqt: {format_updated_time(cur.get('time') or now_local)}")
    lines.append("")
    source_name = str((data.get("_meta") or {}).get("provider") or "Open-Meteo")
    lines.append(f"<i>Ma’lumot manbasi: {esc(source_name)}</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BUGUNGI OB-HAVO
# ---------------------------------------------------------------------------
def _day_part_row(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    temps = [r["temperature"] for r in rows if r["temperature"] is not None]
    probs = [int(r["precipitation_probability"] or 0) for r in rows]
    winds = [r["wind_speed"] for r in rows if r["wind_speed"] is not None]
    hums = [r["humidity"] for r in rows if r["humidity"] is not None]
    rep = rows[len(rows) // 2]
    return {
        "temp": round(sum(temps) / len(temps), 1) if temps else None,
        "temp_min": min(temps) if temps else None,
        "temp_max": max(temps) if temps else None,
        "prob": max(probs) if probs else 0,
        "wind": max(winds) if winds else None,
        "humidity": round(sum(hums) / len(hums)) if hums else None,
        "weather_code": rep.get("weather_code"),
        "is_day": rep.get("is_day", 1),
    }


def format_today_weather(
    data: dict[str, Any],
    city_name: str,
    units: str = "metric",
    air: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    today_date = now_local.date()
    today_str = today_date.isoformat()
    daily_map = _daily_by_date(data)
    today = daily_map.get(today_str)
    lines: list[str] = []
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    lines.append(f"<b>📅 BUGUNGI OB-HAVO — {_title(city_name)}</b>")
    lines.append(f"🗓 {format_date_uz(today_date)}")
    lines.append("")
    if not today:
        lines.append("ℹ️ Bugungi kun uchun ma’lumot API javobida mavjud emas.")
        return "\n".join(lines)

    all_rows = hourly_rows(data)
    tomorrow = today_date + timedelta(days=1)
    parts = [
        ("🌅 Ertalab", "06:00–12:00", [r for r in all_rows if r["time"].date() == today_date and 6 <= r["time"].hour < 12]),
        ("☀️ Kunduz", "12:00–18:00", [r for r in all_rows if r["time"].date() == today_date and 12 <= r["time"].hour < 18]),
        ("🌆 Kechki", "18:00–22:00", [r for r in all_rows if r["time"].date() == today_date and 18 <= r["time"].hour < 22]),
        ("🌙 Tungi", "22:00–06:00", [r for r in all_rows if (r["time"].date() == today_date and r["time"].hour >= 22) or (r["time"].date() == tomorrow and r["time"].hour < 6)]),
    ]
    lines.append("<b>🕰 Kun davomidagi ob-havo:</b>")
    for title, period, rows in parts:
        summary = _day_part_row(rows)
        if not summary:
            lines.append(f"{title} ({period}): ma’lumot mavjud emas")
            continue
        desc, emoji = weather_info(summary["weather_code"], summary["is_day"])
        lines.append(f"{title} ({period}): {emoji} {esc(desc)}")
        lines.append(
            f"   🌡 {fmt_temp(summary['temp'], units)} "
            f"(eng past {fmt_temp(summary['temp_min'], units)}, eng yuqori {fmt_temp(summary['temp_max'], units)})"
            f" · 🌧 {summary['prob']}% · 🌬 {fmt_wind(summary['wind'], units)}"
        )
    lines.append("")

    desc, emoji = weather_info(today.get("weather_code"), 1)
    summary_row = next((s for s in daily_precipitation_summary(data, now_local) if s["date"] == today_str), None)
    lines.append(f"{emoji} <b>Kunlik umumiy:</b> {esc(desc)}")
    lines.append(f"🌡 Eng yuqori harorat: <b>{fmt_temp(today.get('temp_max'), units)}</b>")
    lines.append(f"🌡 Eng past harorat: <b>{fmt_temp(today.get('temp_min'), units)}</b>")
    lines.append(f"🤔 His qilinadi: {fmt_temp(today.get('feels_max'), units)} / {fmt_temp(today.get('feels_min'), units)}")
    if summary_row:
        lines.append(f"🌧 Yomg‘ir ehtimoli: <b>{summary_row['rain_probability']}%</b>")
        if summary_row["snow_probability"] is not None:
            lines.append(f"❄️ Qor ehtimoli: <b>{summary_row['snow_probability']}%</b>")
        else:
            lines.append("❄️ Qor ehtimoli: 0% <i>(API qor signali bermadi)</i>")
    lines.append(f"🌬 Shamol: {fmt_wind(today.get('wind_speed_max'), units)} (shiddat: {fmt_wind(today.get('wind_gusts_max'), units)})")
    humidity = _row_humidity_for_day(data, today_date)
    if humidity is not None:
        lines.append(f"💧 O‘rtacha namlik: {humidity}%")
    lines.append(f"💧 Yog‘in miqdori: {fmt_precip(today.get('precipitation_sum'), units)}")
    if (today.get("snowfall_sum") or 0) > 0:
        lines.append(f"❄️ Qor miqdori: {fmt_snow(today.get('snowfall_sum'), units)}")
    if today.get("uv_index_max") is not None:
        lines.append(f"☀️ UV indeks: {fmt_num(today.get('uv_index_max'), 1)}")
    if air:
        cat = aqi_category(air.get("aqi"))
        if cat:
            lines.append(f"🌬 Havo sifati: {cat['emoji']} {esc(cat['label'])} (AQI {cat['value']})")
        else:
            lines.append("🌬 Havo sifati: ma’lumot mavjud emas")
    lines.append(f"🌅 Quyosh chiqishi: {format_time(today.get('sunrise'))}")
    lines.append(f"🌇 Quyosh botishi: {format_time(today.get('sunset'))}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 3 / 7 / 14 KUNLIK PROGNOZ
# ---------------------------------------------------------------------------
def format_forecast(
    data: dict[str, Any],
    city_name: str,
    units: str = "metric",
    days: int = 7,
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    today_date = now_local.date()
    daily = daily_rows(data)
    summary_map = {s["date"]: s for s in daily_precipitation_summary(data, now_local)}
    rows = [r for r in daily if date.fromisoformat(r["date"]) >= today_date][:days]
    header_map = {
        3: "📆 3 KUNLIK PROGNOZ",
        7: "🗓 HAFTALIK PROGNOZ (7 KUN)",
        14: "📆 14 KUNLIK PROGNOZ",
    }
    title = header_map.get(days, f"📆 {days} KUNLIK PROGNOZ")
    lines: list[str] = []
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    lines.append(f"<b>{title} — {_title(city_name)}</b>")
    lines.append("")
    if not rows:
        lines.append("ℹ️ Prognoz ma’lumotlari API javobida mavjud emas.")
        return "\n".join(lines)

    for idx, row in enumerate(rows):
        day = date.fromisoformat(row["date"])
        desc, emoji = weather_info(row.get("weather_code"), 1)
        rel = "Bugun" if idx == 0 else ("Ertaga" if idx == 1 else format_date_uz(day))
        day_summary = summary_map.get(row["date"])
        rain_prob = day_summary["rain_probability"] if day_summary else 0
        snow_prob = day_summary["snow_probability"] if day_summary else None
        lines.append(f"<b>📅 {rel}</b> — {emoji} {esc(desc)}")
        lines.append(f"   🌡 {fmt_temp(row.get('temp_max'), units)} / {fmt_temp(row.get('temp_min'), units)}")
        prob_line = f"   🌧 Yomg‘ir: {rain_prob}%"
        if snow_prob is not None:
            prob_line += f" · ❄️ Qor: {snow_prob}%"
        lines.append(prob_line)
        lines.append(
            f"   🌬 Shamol: {fmt_wind(row.get('wind_speed_max'), units)} "
            f"(shiddat {fmt_wind(row.get('wind_gusts_max'), units)})"
        )
        humidity = _row_humidity_for_day(data, day)
        extra = []
        if humidity is not None:
            extra.append(f"💧 Namlik: {humidity}%")
        extra.append(f"💧 Yog‘in: {fmt_precip(row.get('precipitation_sum'), units)}")
        if (row.get("snowfall_sum") or 0) >= 0.05:
            extra.append(f"❄️ Qor: {fmt_snow(row.get('snowfall_sum'), units)}")
        lines.append("   " + " · ".join(extra))
        lines.append("")

    if len(rows) < days:
        lines.append(f"ℹ️ API faqat {len(rows)} kunlik prognoz qaytardi; qolgan kunlar uchun ma’lumot mavjud emas.")
    if days >= 7:
        lines.append("ℹ️ <i>Uzoq muddatli prognozning aniqligi pasayishi mumkin. Prognoz taxminiy xarakterga ega.</i>")
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# QUYOSH CHIQISHI VA BOTISHI
# ---------------------------------------------------------------------------
def format_sun_times(data: dict[str, Any], city_name: str, now: datetime | None = None) -> str:
    now_local = forecast_now(data, now)
    today_date = now_local.date()
    rows = [r for r in daily_rows(data) if date.fromisoformat(r["date"]) >= today_date][:7]
    lines = [f"<b>🌅 QUYOSH CHIQISHI VA BOTISHI — {_title(city_name)}</b>", ""]
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    if not rows:
        lines.append("ℹ️ Quyosh chiqishi va botishi ma’lumotlari mavjud emas.")
        return "\n".join(lines)
    for idx, row in enumerate(rows):
        day = date.fromisoformat(row["date"])
        label = "Bugun" if idx == 0 else ("Ertaga" if idx == 1 else format_date_uz(day))
        lines.append(f"<b>📅 {label}</b>")
        lines.append(f"   🌅 Chiqishi: {format_time(row.get('sunrise'))} · 🌇 Botishi: {format_time(row.get('sunset'))}")
        seconds = row.get("daylight_seconds")
        if seconds:
            total_minutes = int(seconds // 60)
            hours, minutes = divmod(total_minutes, 60)
            lines.append(f"   ⏳ Kunduz davomiyligi: {hours} soat {minutes} daqiqa")
        lines.append("")
    lines.append("<i>Vaqtlar shahar mahalliy vaqti bo‘yicha ko‘rsatilgan.</i>")
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# HAVO SIFATI
# ---------------------------------------------------------------------------
def format_air_quality(parsed: dict[str, Any], city_name: str, units: str = "metric") -> str:
    lines = [f"<b>🌬 HAVO SIFATI — {_title(city_name)}</b>", ""]
    notice = _stale_notice(parsed.get("meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    aqi = parsed.get("aqi")
    cat = aqi_category(aqi)
    if cat:
        lines.append(f"{cat['emoji']} <b>{esc(cat['label'])}</b> — AQI: <b>{cat['value']}</b>")
    else:
        lines.append("⚪ AQI: ma’lumot mavjud emas")
    lines.append("<i>Indeks turi: AQI (AQSh standarti, Open-Meteo us_aqi)</i>")
    lines.append("")
    units_map = parsed.get("units") or {}
    pm_unit = units_map.get("pm2_5") or "µg/m³"

    def value_line(label: str, key: str) -> str:
        value = parsed.get(key)
        if value is None:
            return f"{label}: ma’lumot mavjud emas"
        digits = 1 if float(value) < 100 else 0
        return f"{label}: <b>{fmt_num(value, digits)} {pm_unit}</b>"

    lines.append(value_line("PM2.5", "pm2_5"))
    lines.append(value_line("PM10", "pm10"))
    lines.append(value_line("Ozon (O₃)", "ozone"))
    lines.append(value_line("Azot dioksidi (NO₂)", "nitrogen_dioxide"))
    lines.append(value_line("Uglerod oksidi (CO)", "carbon_monoxide"))
    if cat:
        lines.append("")
        lines.append(f"💡 <b>Tavsiya:</b> {esc(cat['advice'])}")
    if parsed.get("time"):
        lines.append(f"🕒 Kuzatilgan vaqt: {format_time(parsed['time'])}")
    lines.append("")
    lines.append("<i>Manba: Open-Meteo Air Quality API. Ko‘rsatkichlar manba qiymatlariga mos.</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# OGOHLANTIRISH XABARLARI
# ---------------------------------------------------------------------------
def _stage_label(stage: str) -> str:
    mapping = {"180": "3 soat oldin", "120": "2 soat oldin", "60": "1 soat oldin", "0": "boshlanishiga yaqin"}
    if stage in mapping:
        return mapping[stage]
    try:
        minutes = int(stage)
    except (TypeError, ValueError):
        return "oldindan"
    if minutes <= 0:
        return "boshlanishiga yaqin"
    if minutes % 60 == 0:
        return f"{minutes // 60} soat oldin"
    return f"{minutes} daqiqa oldin"


def format_precip_alert(
    event: dict[str, Any],
    city_name: str,
    units: str = "metric",
    stage: str = "0",
    updated: bool = False,
    now: datetime | None = None,
) -> str:
    kind = event.get("kind") or "unknown"
    event_type = event.get("event_type") or "unknown"
    meta = PRECIP_KINDS.get(kind) or PRECIP_KINDS["unknown"]
    heading = meta["heading"]
    label = event.get("label") or meta["label"]
    start: datetime = event["start"]
    end: datetime = event["end"]
    if now is None:
        now_local = start.replace(minute=0, second=0, microsecond=0) if start.tzinfo else start
    else:
        now_local = now
    start_text = _format_event_time(start, now_local) + " atrofida"
    end_text = _format_event_time(end, now_local) + " atrofida"
    probability = event.get("probability", 0)
    amount_text = _format_amount(event, units)

    lines: list[str] = [f"<b>{heading}</b>"]
    if updated:
        lines.append("🔄 <i>Yangilangan prognoz</i>")
    lines.append("")
    lines.append(f"📍 Shahar: <b>{esc(city_name)}</b>")
    lines.append("")
    type_labels = {
        "rain": "Yomg‘ir",
        "snow": "Qor",
        "mixed": "Aralash yog‘ingarchilik (yomg‘ir va qor)",
        "freezing_rain": "Muzli yog‘ingarchilik",
        "unknown": "Yog‘ingarchilik turi aniq emas",
    }
    icon = {"rain": "🌧", "snow": "❄️", "mixed": "🌧❄️", "freezing_rain": "🧊", "unknown": "🌫"}.get(event_type, "🌧")
    lines.append(f"{icon} Kutilayotgan hodisa: <b>{esc(label or type_labels.get(event_type, 'Yog‘ingarchilik'))}</b>")
    if event_type == "unknown":
        lines.append("ℹ️ <i>API ma’lumotlari yog‘ingarchilik turini aniq ajratishga imkon bermadi.</i>")
    lines.append("")
    lines.append(f"🕒 Boshlanishi: <b>{esc(start_text)}</b>")
    lines.append(f"🕒 Tugashi: <b>{esc(end_text)}</b>")
    if now is not None and start <= now < end:
        lines.append("ℹ️ <i>Hodisa hozir davom etmoqda.</i>")
    lines.append("")
    lines.append(f"📊 {_probability_label(event_type)}: <b>{fmt_percent(probability)}</b>")
    amount_label = "Kutilayotgan qor miqdori" if event_type == "snow" else "Kutilayotgan miqdor"
    lines.append(f"💧 {amount_label}: <b>{amount_text}</b>")
    temp_value = event.get("temperature")
    if temp_value is not None:
        lines.append(f"🌡 Harorat: <b>{fmt_temp(temp_value, units)}</b>")
    lines.append("")
    lines.append(f"💡 Tavsiya: {esc(meta['advice'])}")
    lines.append("")
    lines.append(f"⏰ Ogohlantirish muddati: {esc(_stage_label(str(stage)))}")
    footer_action = {
        "rain": "yomg‘ir prognozini", "snow": "qor prognozini",
        "mixed": "aralash yog‘ingarchilikni", "freezing_rain": "muzli yog‘in xavfini",
        "unknown": "yog‘ingarchilikni",
    }.get(event_type, "ob-havoni")
    lines.append(f"Meteora AI {footer_action} kuzatmoqda.")
    lines.append(f"<i>{FOOTER_DISCLAIMER}</i>")
    return "\n".join(lines)


def format_hazard_alert(
    hazard: dict[str, Any],
    city_name: str,
    units: str = "metric",
    now: datetime | None = None,
) -> str:
    hazard_type = hazard.get("hazard_type", "")
    meta = HAZARD_META.get(hazard_type, {"heading": "⚠️ OB-HAVO OGOHLANTIRISHI", "label": "Ob-havo hodisasi"})
    details = hazard.get("details") or {}
    start: datetime = hazard["start"]
    end: datetime = hazard["end"]
    now_local = now or start
    lines: list[str] = [f"<b>{meta['heading']}</b>", ""]
    lines.append(f"📍 Shahar: <b>{esc(city_name)}</b>")
    lines.append("")
    lines.append(f"⚠️ Kutilayotgan hodisa: <b>{esc(meta['label'])}</b>")
    lines.append(f"🕒 Boshlanishi: <b>{esc(_format_event_time(start, now_local) + ' atrofida')}</b>")
    lines.append(f"🕒 Tugashi: <b>{esc(_format_event_time(end, now_local) + ' atrofida')}</b>")
    lines.append("")

    if hazard_type == "thunderstorm":
        lines.append(f"📊 Ehtimol: <b>{fmt_percent(details.get('probability'))}</b>")
        if details.get("max_gust"):
            lines.append(f"💨 Shamol shiddati: <b>{fmt_wind(details.get('max_gust'), units)} gacha</b>")
        if details.get("hail"):
            lines.append("🧊 Do‘l yog‘ishi mumkin")
        advice = "Ochiq joylarda, suv havzalari yaqinida va baland daraxtlar ostida turmang. Elektr jihozlarini ehtiyot qiling."
    elif hazard_type == "wind":
        if details.get("max_wind") is not None:
            lines.append(f"🌬 Shamol tezligi: <b>{fmt_wind(details.get('max_wind'), units)} gacha</b>")
        if details.get("max_gust") is not None:
            lines.append(f"💨 Shamol shiddati: <b>{fmt_wind(details.get('max_gust'), units)} gacha</b>")
        lines.append(f"🧭 Yo‘nalish: {esc(wind_direction_label(details.get('direction')))}")
        advice = "Yengil narsalarni mahkamlang, imoratlar va daraxtlar yonida ehtiyot bo‘ling, sayohatni kechiktirish mumkin."
    elif hazard_type == "fog":
        if details.get("min_visibility_m") is not None:
            lines.append(f"👁 Ko‘rinish masofasi: <b>{fmt_visibility(details.get('min_visibility_m'), units)} gacha kamayadi</b>")
        advice = "Haydovchilar tezlikni kamaytirsin va uzoq chiroqlardan foydalansin; piyodalar ehtiyot bo‘lsin."
    elif hazard_type == "freeze":
        lines.append(f"🌡 Harorat: <b>{fmt_temp(details.get('min_temp'), units)} gacha</b>")
        lines.append(f"📊 Yog‘in ehtimoli: <b>{fmt_percent(details.get('probability'))}</b>")
        if details.get("rain_mm"):
            lines.append(f"💧 Kutilayotgan yomg‘ir: {fmt_precip(details.get('rain_mm'), units)}")
        lines.append("🧊 Yo‘llar va piyodalar yo‘laklari muzlashi mumkin")
        advice = "Haydashda tezlikni kamaytiring, tormozlash masofasini oshiring, silliq taglikdan foydalaning."
    elif hazard_type == "heat":
        lines.append(f"🌡 Harorat: <b>{fmt_temp(details.get('max_temp'), units)} gacha</b>")
        if details.get("max_feels") is not None:
            lines.append(f"🤔 His qilinadigan harorat: <b>{fmt_temp(details.get('max_feels'), units)} gacha</b>")
        advice = "Ko‘proq suv iching, kunning issiq soatlarida soyada bo‘ling, yengil kiyim kiying."
    elif hazard_type == "cold":
        lines.append(f"🌡 Harorat: <b>{fmt_temp(details.get('min_temp'), units)} gacha</b>")
        if details.get("min_feels") is not None:
            lines.append(f"🤔 His qilinadigan harorat: <b>{fmt_temp(details.get('min_feels'), units)} gacha</b>")
        advice = "Bir necha qavat issiq kiyim kiying, ochiq terini himoya qiling, tashqarida uzoq turmang."
    elif hazard_type == "temp_change":
        lines.append(
            f"🌡 Harorat: <b>{fmt_temp(details.get('from_temp'), units)} → {fmt_temp(details.get('to_temp'), units)}</b> "
            f"(3 soat ichida, {fmt_temp(details.get('change'), units, signed=True)} o‘zgarish)"
        )
        if details.get("direction") == "cooling":
            advice = "Keskin sovish kutilmoqda: issiq kiyim tayyorlab qo‘ying va sog‘lig‘ingizga e’tibor bering."
        else:
            advice = "Keskin isish kutilmoqda: kiyimni moslang va yetarli suv iching."
    else:
        advice = "Ob-havo o‘zgarishlariga ehtiyot bo‘ling."

    lines.append("")
    lines.append(f"💡 Tavsiya: {esc(advice)}")
    lines.append("")
    lines.append("Meteora AI ushbu hodisani kuzatmoqda.")
    lines.append(f"<i>{FOOTER_DISCLAIMER}</i>")
    return "\n".join(lines)


def format_air_quality_alert(parsed: dict[str, Any], city_name: str, threshold: int) -> str:
    cat = aqi_category(parsed.get("aqi")) or {"emoji": "⚪", "label": "Noma’lum", "advice": "", "value": parsed.get("aqi") or 0}
    lines = [
        "<b>🌬 HAVO SIFATI OGOHLANTIRISHI</b>",
        "",
        f"📍 Shahar: <b>{esc(city_name)}</b>",
        f"{cat['emoji']} AQI: <b>{cat['value']}</b> — {esc(cat['label'])}",
        f"📏 Belgilangan chegara: {threshold}",
        "",
        f"💡 Tavsiya: {esc(cat['advice'])}",
        "",
        "Meteora AI havo sifatini kuzatmoqda.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# YOMG‘IR / QOR PROGNOZI BO‘LIMLARI
# ---------------------------------------------------------------------------
def format_precip_forecast(
    data: dict[str, Any],
    city_name: str,
    units: str,
    event_type: str,
    events: list[dict[str, Any]],
    hourly: list[dict[str, Any]],
    now: datetime | None = None,
) -> str:
    """event_type: 'rain' yoki 'snow'. events — barcha turlar bo‘yicha tahlil natijasi."""
    now_local = forecast_now(data, now)
    today = now_local.date()
    tomorrow = today + timedelta(days=1)
    is_rain = event_type == "rain"
    target_events = [e for e in events if e["event_type"] == event_type]
    title = "🌧 YOMG‘IR PROGNOZI" if is_rain else "❄️ QOR PROGNOZI"
    no_text = (
        "☀️ Hozirgi prognozga ko‘ra, tanlangan davrda yomg‘ir kutilmayapti."
        if is_rain else
        "☀️ Hozirgi prognozga ko‘ra, tanlangan davrda qor yog‘ishi kutilmayapti."
    )
    emoji = "🌧" if is_rain else "❄️"

    def summarize(day: date) -> str:
        matched = [
            e for e in target_events
            if e["start"].date() <= day <= (e["end"] - timedelta(seconds=1)).date()
        ]
        if not matched:
            return no_text
        matched.sort(key=lambda e: e["start"])
        first, last = matched[0], max(matched, key=lambda e: e["end"])
        prob = max(int(e["probability"]) for e in matched)
        amount = sum(float(e["expected_amount"]) for e in matched)
        if is_rain:
            amount_text = fmt_precip(amount, units)
        else:
            amount_text = fmt_snow(amount, units)
        label = first.get("label") or ("Yomg‘ir" if is_rain else "Qor")
        window = _window_text(first["start"], last["end"], now_local)
        return (
            f"{emoji} <b>{esc(label)}</b> kutilmoqda\n"
            f"   🕒 {window}\n"
            f"   📊 Ehtimol: <b>{prob}%</b> · 💧 Miqdor: <b>{amount_text}</b>\n"
            f"   ⏳ Tugashi: {_format_event_time(last['end'], now_local)} atrofida"
        )

    lines: list[str] = []
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    lines.append(f"<b>{title} — {_title(city_name)}</b>")
    lines.append("")
    lines.append(f"<b>📅 Bugun ({format_date_uz(today)}):</b>")
    lines.append(summarize(today))
    lines.append("")
    lines.append(f"<b>📅 Ertaga ({format_date_uz(tomorrow)}):</b>")
    lines.append(summarize(tomorrow))
    lines.append("")

    # Boshqa yog‘in turlari bo‘yicha eslatma
    other_labels = []
    for other_type in ("mixed", "freezing_rain", "unknown"):
        for day in (today, tomorrow):
            if any(
                e["event_type"] == other_type and e["start"].date() <= day <= (e["end"] - timedelta(seconds=1)).date()
                for e in events
            ):
                other_labels.append(EVENT_TYPE_LABELS[other_type])
                break
    if other_labels:
        lines.append("ℹ️ <i>Shuningdek, alohida tur sifatida qayd etilgan: " + "; ".join(esc(x) for x in other_labels) + ". Batafsil ma’lumot — «⚠️ Ob-havo ogohlantirishlari» bo‘limida.</i>")
        lines.append("")

    if hourly:
        lines.append("<b>🕰 Keyingi 24 soatda ehtimoliy soatlar:</b>")
        for item in hourly[:8]:
            amount_value = item["amount"]
            amount_text = fmt_precip(amount_value, units) if is_rain else fmt_snow(amount_value, units)
            t_emoji = "🌧" if is_rain else "❄️"
            lines.append(f"{t_emoji} {format_time(item['time'])} — <b>{item['probability']}%</b>, {amount_text}")
        if len(hourly) > 8:
            lines.append(f"… yana {len(hourly) - 8} ta soat")
        lines.append("")

    if not any(target_events):
        # Aniq talab qilingan matn alohida qatorda ham bo‘lsin
        lines.append("<i>Keyingi 72 soat uchun yomg‘ir/qor hodisalari aniqlanmadi.</i>" if False else "<i>Prognoz taxminiy bo‘lishi mumkin.</i>")
    else:
        lines.append("<i>Prognoz taxminiy bo‘lishi mumkin.</i>")
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# OGOHLANTIRISHLAR BO‘LIMI
# ---------------------------------------------------------------------------
def format_alerts_overview(
    data: dict[str, Any],
    city_name: str,
    units: str,
    events: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    horizon = now_local + timedelta(hours=48)
    upcoming_events = [e for e in events if e["end"] > now_local and e["start"] <= horizon]
    upcoming_hazards = [h for h in hazards if h["end"] > now_local and h["start"] <= horizon]
    lines: list[str] = []
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    lines.append(f"<b>⚠️ OB-HAVO OGOHLANTIRISHLARI — {_title(city_name)}</b>")
    lines.append("<i>Keyingi 48 soat uchun prognoz asosida</i>")
    lines.append("")
    if not upcoming_events and not upcoming_hazards:
        lines.append("✅ Hozircha keyingi 48 soat uchun muhim ob-havo ogohlantirishlari aniqlanmadi.")
        lines.append("")
        lines.append("<i>Prognoz o‘zgarsa, Meteora AI sizni oldindan xabardor qiladi.</i>")
        return "\n".join(lines)

    if upcoming_events:
        lines.append("<b>🌧 Yog‘ingarchilik:</b>")
        for event in upcoming_events:
            lines.extend(_event_lines(event, units, now_local, compact=True))
            lines.append(f"   🕒 {_window_text(event['start'], event['end'], now_local)}")
        lines.append("")
    if upcoming_hazards:
        lines.append("<b>⚠️ Boshqa xavfli hodisalar:</b>")
        for hazard in upcoming_hazards:
            meta = HAZARD_META.get(hazard["hazard_type"], {"label": hazard.get("label", "Hodisa"), "emoji": "⚠️"})
            details = hazard.get("details") or {}
            extra = ""
            if hazard["hazard_type"] == "wind":
                extra = f" — {fmt_wind(details.get('max_gust') or details.get('max_wind'), units)} gacha"
            elif hazard["hazard_type"] == "fog" and details.get("min_visibility_m") is not None:
                extra = f" — ko‘rinish {fmt_visibility(details.get('min_visibility_m'), units)} gacha"
            elif hazard["hazard_type"] in ("heat", "cold") and details.get("max_temp") is not None or details.get("min_temp") is not None:
                val = details.get("max_temp") if details.get("max_temp") is not None else details.get("min_temp")
                extra = f" — {fmt_temp(val, units)} gacha"
            elif hazard["hazard_type"] == "freeze":
                extra = f" — {fmt_temp(details.get('min_temp'), units)} gacha"
            elif hazard["hazard_type"] == "temp_change":
                extra = f" — 3 soatda {fmt_temp(details.get('change'), units, signed=True)}"
            lines.append(
                f"{meta.get('emoji', '⚠️')} <b>{esc(meta['label'])}</b>: "
                f"{_window_text(hazard['start'], hazard['end'], now_local)}{extra}"
            )
        lines.append("")
    lines.append("<i>Ogohlantirishlar prognozga asoslanadi va 100% kafolat bermaydi. Shaxsiy bildirishnomalarni «⚙️ Sozlamalar» bo‘limida boshqarishingiz mumkin.</i>")
    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# KUNLIK VA KECHKI HISOBOTLAR
# ---------------------------------------------------------------------------
def _report_alert_lines(
    target_day: date, units: str, events: list[dict[str, Any]], hazards: list[dict[str, Any]], now_local: datetime
) -> list[str]:
    lines: list[str] = []
    for event in events:
        if event["start"].date() <= target_day <= (event["end"] - timedelta(seconds=1)).date():
            label = event.get("label") or EVENT_TYPE_LABELS.get(event["event_type"], "Yog‘ingarchilik")
            window = _window_text(event["start"], event["end"], now_local)
            lines.append(f"• {esc(label)}: {window}, ehtimol {event.get('probability', 0)}%, {_format_amount(event, units)}")
    for hazard in hazards:
        if hazard["start"].date() <= target_day <= (hazard["end"] - timedelta(seconds=1)).date():
            meta = HAZARD_META.get(hazard["hazard_type"], {"label": "Ob-havo hodisasi"})
            lines.append(f"• {esc(meta['label'])}: {_window_text(hazard['start'], hazard['end'], now_local)}")
    return lines[:5]


def format_daily_report(
    data: dict[str, Any],
    city_name: str,
    units: str,
    air: dict[str, Any] | None,
    events: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    today_date = now_local.date()
    today_str = today_date.isoformat()
    daily_map = _daily_by_date(data)
    today = daily_map.get(today_str)
    lines = [
        "🌅 <b>XAYRLI TONG!</b>",
        f"<b>KUNLIK OB-HAVO HISOBOTI — {_title(city_name)}</b>",
        f"🗓 {format_date_uz(today_date)}",
        "",
    ]
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    if not today:
        lines.append("ℹ️ Bugungi kun uchun ma’lumotlar mavjud emas.")
        return "\n".join(lines)
    desc, emoji = weather_info(today.get("weather_code"), 1)
    summary = next((s for s in daily_precipitation_summary(data, now_local) if s["date"] == today_str), None)
    lines.append(f"{emoji} <b>Bugungi ob-havo:</b> {esc(desc)}")
    lines.append(f"🌡 Harorat: <b>{fmt_temp(today.get('temp_max'), units)}</b> / {fmt_temp(today.get('temp_min'), units)}")
    lines.append(f"🌧 Yomg‘ir ehtimoli: <b>{summary['rain_probability'] if summary else 0}%</b>")
    if summary and summary["snow_probability"] is not None:
        lines.append(f"❄️ Qor ehtimoli: <b>{summary['snow_probability']}%</b>")
    else:
        lines.append("❄️ Qor ehtimoli: 0% <i>(qor signali yo‘q)</i>")
    lines.append(f"🌬 Shamol: {fmt_wind(today.get('wind_speed_max'), units)} (shiddat {fmt_wind(today.get('wind_gusts_max'), units)})")
    if air:
        cat = aqi_category(air.get("aqi"))
        if cat:
            lines.append(f"🌬 Havo sifati: {cat['emoji']} {esc(cat['label'])} (AQI {cat['value']})")
        else:
            lines.append("🌬 Havo sifati: ma’lumot mavjud emas")
    lines.append(f"🌅 Quyosh chiqishi: {format_time(today.get('sunrise'))}")
    lines.append(f"🌇 Quyosh botishi: {format_time(today.get('sunset'))}")
    lines.append("")
    alert_lines = _report_alert_lines(today_date, units, events, hazards, now_local)
    if alert_lines:
        lines.append("<b>⚠️ Muhim ogohlantirishlar:</b>")
        lines.extend(alert_lines)
    else:
        lines.append("✅ <b>Muhim ogohlantirishlar:</b> hozircha kutilmaydi.")
    lines.append("")
    lines.append("<i>Yaxshi kun tilaymiz! Sozlamalarni «⚙️ Sozlamalar» bo‘limida o‘zgartirishingiz mumkin.</i>")
    return "\n".join(lines)


def format_evening_report(
    data: dict[str, Any],
    city_name: str,
    units: str,
    air: dict[str, Any] | None,
    events: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
    now: datetime | None = None,
) -> str:
    now_local = forecast_now(data, now)
    tomorrow_date = now_local.date() + timedelta(days=1)
    tomorrow_str = tomorrow_date.isoformat()
    daily_map = _daily_by_date(data)
    tomorrow = daily_map.get(tomorrow_str)
    lines = [
        "🌙 <b>XAYRLI KECH!</b>",
        f"<b>ERTANGI KUN UCHUN OB-HAVO — {_title(city_name)}</b>",
        f"🗓 {format_date_uz(tomorrow_date)}",
        "",
    ]
    notice = _stale_notice(data.get("_meta")).rstrip("\n")
    if notice:
        lines.extend([notice, ""])
    if not tomorrow:
        lines.append("ℹ️ Ertangi kun uchun ma’lumotlar mavjud emas.")
        return "\n".join(lines)
    desc, emoji = weather_info(tomorrow.get("weather_code"), 1)
    summary = next((s for s in daily_precipitation_summary(data, now_local) if s["date"] == tomorrow_str), None)
    lines.append(f"{emoji} <b>Ertangi ob-havo:</b> {esc(desc)}")
    lines.append(f"🌡 Harorat: <b>{fmt_temp(tomorrow.get('temp_max'), units)}</b> / {fmt_temp(tomorrow.get('temp_min'), units)}")
    if summary and summary["has_rain_signal"]:
        lines.append(f"🌧 Yomg‘ir ehtimoli: <b>{summary['rain_probability']}%</b>")
    else:
        lines.append("🌧 Yomg‘ir ehtimoli: 0%")
    if summary and summary["snow_probability"] is not None:
        lines.append(f"❄️ Qor ehtimoli: <b>{summary['snow_probability']}%</b>")
    else:
        lines.append("❄️ Qor ehtimoli: 0% <i>(qor signali yo‘q)</i>")
    lines.append(f"🌬 Shamol: {fmt_wind(tomorrow.get('wind_speed_max'), units)} (shiddat {fmt_wind(tomorrow.get('wind_gusts_max'), units)})")
    if air:
        cat = aqi_category(air.get("aqi"))
        if cat:
            lines.append(f"🌬 Havo sifati (hozirgi): {cat['emoji']} {esc(cat['label'])} (AQI {cat['value']})")
    lines.append(f"🌅 Quyosh chiqishi: {format_time(tomorrow.get('sunrise'))}")
    lines.append(f"🌇 Quyosh botishi: {format_time(tomorrow.get('sunset'))}")
    lines.append("")
    alert_lines = _report_alert_lines(tomorrow_date, units, events, hazards, now_local)
    if alert_lines:
        lines.append("<b>⚠️ Ertangi muhim ogohlantirishlar:</b>")
        lines.extend(alert_lines)
    else:
        lines.append("✅ <b>Ertangi muhim ogohlantirishlar:</b> hozircha kutilmaydi.")
    lines.append("")
    lines.append("<i>Yaxshi dam oling! Ertaga ham Meteora AI yoningizda.</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# AI UCHUN QISQA KONTEKST
# ---------------------------------------------------------------------------
def build_ai_context(
    data: dict[str, Any],
    city_name: str,
    units: str,
    air: dict[str, Any] | None,
    events: list[dict[str, Any]],
    hazards: list[dict[str, Any]],
    now: datetime | None = None,
) -> str:
    """LLM va ichki yordamchi uchun faqat haqiqiy API ma’lumotlaridan matn tuzadi."""
    now_local = forecast_now(data, now)
    cur = current_row(data)
    desc, _ = weather_info(cur.get("weather_code"), cur.get("is_day"))
    lines = [
        f"Shahar: {city_name}",
        f"Mahalliy vaqt: {now_local.strftime('%Y-%m-%d %H:%M')} ({data.get('timezone', '')})",
        f"HOZIRGI OB-HAVO: harorat {fmt_temp(cur.get('temperature'), units)}, his qilinadi {fmt_temp(cur.get('apparent_temperature'), units)}, "
        f"holat: {desc}, namlik {fmt_percent(cur.get('humidity'))}, shamol {fmt_wind(cur.get('wind_speed'), units)} "
        f"({wind_direction_label(cur.get('wind_direction'))}), yog‘in {fmt_precip(cur.get('precipitation'), units)}, "
        f"bulutlilik {fmt_percent(cur.get('cloud_cover'))}, bosim {fmt_pressure(cur.get('pressure'))}.",
    ]
    summaries = daily_precipitation_summary(data, now_local)
    daily = daily_rows(data)
    lines.append("KUNLIK PROGNOZ (birinchi 3 kun):")
    for idx, row in enumerate([r for r in daily if date.fromisoformat(r["date"]) >= now_local.date()][:3]):
        s = next((x for x in summaries if x["date"] == row["date"]), None)
        d, _ = weather_info(row.get("weather_code"), 1)
        snow_txt = f", qor ehtimoli {s['snow_probability']}%" if s and s["snow_probability"] is not None else ", qor signali yo‘q"
        lines.append(
            f"- {row['date']} ({'bugun' if idx == 0 else ('ertaga' if idx == 1 else 'indinga')}): {d}, "
            f"harorat {fmt_temp(row.get('temp_max'), units)} / {fmt_temp(row.get('temp_min'), units)}, "
            f"yomg‘ir ehtimoli {s['rain_probability'] if s else 0}%{snow_txt}, shamol {fmt_wind(row.get('wind_speed_max'), units)}."
        )
    lines.append("YOG‘INGARCHILIK HODISALARI (keyingi 72 soat, faqat API signallari asosida):")
    if events:
        for e in events[:10]:
            lines.append(
                f"- {EVENT_TYPE_LABELS.get(e['event_type'], 'Yog‘in')} ({e.get('label', '')}): "
                f"{e['start'].strftime('%Y-%m-%d %H:%M')} — {e['end'].strftime('%H:%M')}, "
                f"ehtimol {e.get('probability', 0)}%, miqdor {_format_amount(e, units)}."
            )
        if not any(e["event_type"] in ("rain", "snow", "mixed", "freezing_rain") for e in events):
            lines.append("- Faqat turi noaniq yog‘in signallari bor.")
    else:
        lines.append("- Yomg‘ir, qor yoki boshqa yog‘in hodisalari aniqlanmadi.")
    if hazards:
        lines.append("BOSHQA XAVFLI HODISALAR (keyingi 48 soat):")
        for h in hazards[:10]:
            extra = ""
            det = h.get("details") or {}
            if h["hazard_type"] == "wind":
                extra = f", shamol {fmt_wind(det.get('max_gust') or det.get('max_wind'), units)} gacha"
            elif h["hazard_type"] in ("heat", "cold"):
                val = det.get("max_temp") if det.get("max_temp") is not None else det.get("min_temp")
                extra = f", harorat {fmt_temp(val, units)} gacha"
            elif h["hazard_type"] == "freeze":
                extra = f", harorat {fmt_temp(det.get('min_temp'), units)} gacha"
            elif h["hazard_type"] == "fog":
                extra = f", ko‘rinish {fmt_visibility(det.get('min_visibility_m'), units)} gacha" if det.get("min_visibility_m") is not None else ""
            lines.append(
                f"- {HAZARD_META.get(h['hazard_type'], {}).get('label', h.get('label'))}: "
                f"{h['start'].strftime('%Y-%m-%d %H:%M')} — {h['end'].strftime('%H:%M')}{extra}."
            )
    else:
        lines.append("Boshqa xavfli hodisalar (momaqaldiroq, kuchli shamol, tuman, muzlash, issiq, sovuq): aniqlanmadi.")
    if air:
        cat = aqi_category(air.get("aqi"))
        if cat:
            lines.append(f"HAVO SIFATI: AQI {cat['value']} ({cat['label']}), PM2.5 {fmt_num(air.get('pm2_5'))} µg/m³, PM10 {fmt_num(air.get('pm10'))} µg/m³.")
        else:
            lines.append("HAVO SIFATI: ma’lumot mavjud emas.")
    else:
        lines.append("HAVO SIFATI: ma’lumot olinmadi.")
    lines.append("Eslatma: barcha prognozlar taxminiy, 100% kafolat emas.")
    return "\n".join(lines)
