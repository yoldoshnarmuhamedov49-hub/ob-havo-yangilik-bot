"""Umumiy yordamchi funksiyalar: birliklar, formatlash, tekshirish."""
from __future__ import annotations

import html
import math
import re
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from utils.constants import AQI_CATEGORIES, UNKNOWN_WEATHER, WIND_DIRECTIONS_UZ, WMO_INFO


# ---------------------------------------------------------------------------
# XAVFSIZ MATN
# ---------------------------------------------------------------------------
def esc(value: Any) -> str:
    """Telegram HTML parse_mode uchun xavfsiz matn."""
    return html.escape("" if value is None else str(value), quote=False)


def strip_html(value: Any) -> str:
    """HTML teglari va ortiqcha bo‘shliqlarni olib tashlaydi."""
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def truncate(text: str, limit: int = 300, suffix: str = "…") -> str:
    text = (text or "").strip()
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(0, limit - len(suffix))].rstrip() + suffix


def normalize_city_query(query: str) -> str:
    """Shahar nomini tozalaydi va uzunligini cheklaydi."""
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    cleaned = re.sub(r"[<>\"'`;\\]", "", cleaned)
    return cleaned[:80]


# ---------------------------------------------------------------------------
# RAQAMLAR VA BIRLIKLAR
# ---------------------------------------------------------------------------
def to_float(value: Any, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(result) or math.isinf(result):
        return default
    return result


def to_int(value: Any, default: int | None = None) -> int | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def fmt_num(value: Any, digits: int = 1, default: str = "—") -> str:
    number = to_float(value)
    if number is None:
        return default
    if digits <= 0:
        return str(int(round(number)))
    return f"{number:.{digits}f}".replace(".", ",")


def convert_temp(celsius: Any, units: str = "metric") -> float | None:
    value = to_float(celsius)
    if value is None:
        return None
    if units == "imperial":
        return value * 9.0 / 5.0 + 32.0
    return value


def temp_unit(units: str = "metric") -> str:
    return "°F" if units == "imperial" else "°C"


def fmt_temp(celsius: Any, units: str = "metric", signed: bool = True) -> str:
    value = convert_temp(celsius, units)
    if value is None:
        return "—"
    rounded = int(round(value))
    sign = "+" if rounded > 0 and signed else ""
    return f"{sign}{rounded}{temp_unit(units)}"


def fmt_temp_short(celsius: Any, units: str = "metric") -> str:
    return fmt_temp(celsius, units, signed=True)


def wind_value(kmh: Any, units: str = "metric") -> float | None:
    value = to_float(kmh)
    if value is None:
        return None
    return value * 0.621371 if units == "imperial" else value


def wind_unit(units: str = "metric") -> str:
    return "milya/soat" if units == "imperial" else "km/soat"


def fmt_wind_value(kmh: Any, units: str = "metric", digits: int = 0) -> str:
    value = wind_value(kmh, units)
    if value is None:
        return "—"
    return f"{fmt_num(value, digits)}{' ' + wind_unit(units) if digits >= 0 else ''}"


def fmt_wind(kmh: Any, units: str = "metric") -> str:
    value = wind_value(kmh, units)
    if value is None:
        return "—"
    digits = 0 if units == "metric" or value >= 10 else 1
    return f"{fmt_num(value, digits)} {wind_unit(units)}"


def fmt_precip(mm: Any, units: str = "metric", digits: int = 1) -> str:
    value = to_float(mm)
    if value is None:
        return "—"
    if units == "imperial":
        inches = value / 25.4
        return f"{inches:.2f} dyuym" if inches < 1 else f"{fmt_num(inches, 2)} dyuym"
    return f"{fmt_num(value, digits)} mm"


def fmt_snow(cm: Any, units: str = "metric", digits: int = 1) -> str:
    value = to_float(cm)
    if value is None:
        return "—"
    if units == "imperial":
        return f"{fmt_num(value / 2.54, 2)} dyuym"
    return f"{fmt_num(value, digits)} sm"


def fmt_visibility(meters: Any, units: str = "metric") -> str:
    value = to_float(meters)
    if value is None:
        return "—"
    if units == "imperial":
        miles = value / 1609.344
        return f"{fmt_num(miles, 1)} milya"
    return f"{fmt_num(value / 1000.0, 1)} km"


def fmt_wave_height(meters: Any, units: str = "metric") -> str:
    value = to_float(meters)
    if value is None:
        return "—"
    if units == "imperial":
        return f"{fmt_num(value * 3.28084, 1)} fut"
    return f"{fmt_num(value, 1)} m"


def fmt_pressure(hpa: Any) -> str:
    value = to_float(hpa)
    if value is None:
        return "—"
    return f"{int(round(value))} hPa"


def fmt_percent(value: Any) -> str:
    number = to_int(value)
    return "—" if number is None else f"{number}%"


# ---------------------------------------------------------------------------
# OB-HAVO TAVSIFI
# ---------------------------------------------------------------------------
def weather_info(code: Any, is_day: Any = 1) -> tuple[str, str]:
    """WMO kodidan (tavsif, emoji) qaytaradi."""
    try:
        code_int = int(code)
    except (TypeError, ValueError):
        return UNKNOWN_WEATHER[0], UNKNOWN_WEATHER[1]
    info = WMO_INFO.get(code_int)
    if not info:
        return UNKNOWN_WEATHER[0], UNKNOWN_WEATHER[1]
    desc, day_emoji, night_emoji = info
    night = False
    if is_day is not None:
        try:
            night = int(is_day) == 0
        except (TypeError, ValueError):
            night = False
    return desc, (night_emoji if night else day_emoji)


def weather_description(code: Any, is_day: Any = 1) -> str:
    return weather_info(code, is_day)[0]


def weather_emoji(code: Any, is_day: Any = 1) -> str:
    return weather_info(code, is_day)[1]


def wind_direction_label(degrees: Any) -> str:
    value = to_float(degrees)
    if value is None:
        return "—"
    idx = int((value % 360) / 45.0 + 0.5) % 8
    return WIND_DIRECTIONS_UZ[idx]


def aqi_category(aqi: Any) -> dict[str, Any] | None:
    value = to_int(aqi)
    if value is None or value < 0:
        return None
    for upper, emoji, label, advice in AQI_CATEGORIES:
        if value <= upper:
            return {"emoji": emoji, "label": label, "advice": advice, "value": value}
    last = AQI_CATEGORIES[-1]
    return {"emoji": last[1], "label": last[2], "advice": last[3], "value": value}


# ---------------------------------------------------------------------------
# KIRISHNI TEKSHIRISH
# ---------------------------------------------------------------------------
def validate_time_str(value: str) -> str:
    """'HH:MM' formatini tekshiradi va normallashtiradi."""
    raw = (value or "").strip().replace(".", ":").replace(" ", ":")
    match = re.fullmatch(r"(\d{1,2}):?(\d{2})", raw)
    if not match:
        raise ValueError("Vaqtni HH:MM ko‘rinishida kiriting (masalan, 07:30).")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Soat 00:00 dan 23:59 gacha bo‘lishi kerak.")
    return f"{hour:02d}:{minute:02d}"


def parse_csv_ints(value: str, minimum: int = 0, maximum: int = 1440) -> list[int]:
    parts = [p.strip() for p in str(value or "").replace(";", ",").split(",") if p.strip()]
    if not parts:
        raise ValueError("Kamida bitta butun son kiriting.")
    result: list[int] = []
    for part in parts:
        if not re.fullmatch(r"-?\d+", part):
            raise ValueError("Faqat butun sonlarni vergul bilan kiriting (masalan, 180,120,60,0).")
        number = int(part)
        if not (minimum <= number <= maximum):
            raise ValueError(f"Qiymatlar {minimum} va {maximum} orasida bo‘lishi kerak.")
        if number not in result:
            result.append(number)
    return sorted(result, reverse=True)


def parse_float(value: Any) -> float:
    text = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        raise ValueError("Son kiriting.")
    return float(text)


def parse_int(value: Any) -> int:
    text = str(value).strip()
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError("Butun son kiriting.")
    return int(text)


def validate_setting_value(spec: Any, raw: Any) -> str:
    """SettingSpec bo‘yicha qiymatni tekshiradi va saqlash uchun satr qaytaradi."""
    kind = spec.kind
    if kind == "bool":
        text = str(raw).strip().lower()
        if text in {"1", "true", "yoq", "yoqilgan", "on", "ha"}:
            return "1"
        if text in {"0", "false", "o‘chiq", "ochirilgan", "off", "yo‘q"}:
            return "0"
        raise ValueError("Faqat 1 (yoqish) yoki 0 (o‘chirish) kiriting.")
    if kind == "int":
        number = parse_int(raw)
    elif kind == "float":
        number = parse_float(raw)
    elif kind == "time":
        return validate_time_str(str(raw))
    elif kind == "csv_int":
        numbers = parse_csv_ints(str(raw), int(spec.min_value or 0), int(spec.max_value or 1440))
        return ",".join(str(n) for n in numbers)
    else:
        return str(raw).strip()[:500]
    if spec.min_value is not None and number < spec.min_value:
        raise ValueError(f"Qiymat {spec.min_value:g} dan kichik bo‘lishi mumkin emas.")
    if spec.max_value is not None and number > spec.max_value:
        raise ValueError(f"Qiymat {spec.max_value:g} dan katta bo‘lishi mumkin emas.")
    if kind == "int":
        return str(int(number))
    return f"{float(number):g}"


def setting_display_value(spec: Any, raw: Any) -> str:
    """Sozlama qiymatini foydalanuvchiga o‘qiladigan ko‘rinishda qaytaradi."""
    if raw is None:
        raw = spec.default
    if spec.kind == "bool":
        return "✅ Yoqilgan" if str(raw) in {"1", "True", "true"} else "❌ O‘chirilgan"
    text = str(raw)
    if spec.kind == "time":
        return text
    if spec.key == "monitor_interval_minutes":
        return f"{text} daqiqa"
    if spec.key == "repeat_cooldown_minutes":
        return f"{text} daqiqa"
    if spec.key == "update_significant_minutes":
        return f"{text} daqiqa"
    if spec.key == "lead_times_minutes":
        try:
            mins = parse_csv_ints(text, 0, 1440)
        except ValueError:
            return text
        parts = []
        for m in mins:
            parts.append(f"{m} daq" if m < 60 else (f"{m // 60} soat" if m % 60 == 0 else f"{m // 60} soat {m % 60} daq"))
        return ", ".join(parts)
    if spec.kind == "int":
        suffix = "%" if "ehtimoli" in spec.label or "o‘zgarishi (%)" in spec.label else ""
        return f"{text}{suffix}"
    if spec.kind == "float":
        return text.replace(".", ",")
    return text


def format_channel_link(username: str | None, invite_link: str | None = None) -> str | None:
    if invite_link:
        return invite_link
    if username:
        return f"https://t.me/{username.lstrip('@')}"
    return None


# ---------------------------------------------------------------------------
# KANAL / GURUH MANZILLARI
# ---------------------------------------------------------------------------
_TME_HOSTS = {"t.me", "www.t.me", "telegram.me", "www.telegram.me", "telegram.dog", "www.telegram.dog"}
_TME_RESERVED_PATHS = {"share", "addlist", "addstickers", "proxy", "socks", "iv", "bg", "addemoji", "boost"}
_USERNAME_RE = re.compile(r"[A-Za-z0-9_]{3,32}")
_NUMERIC_CHAT_ID_RE = re.compile(r"-?\d{4,20}")
_INVITE_LINK_ERROR = (
    "Taklif havolasi (<code>t.me/+...</code>) orqali kanal ID sini aniqlab bo‘lmaydi. "
    "Birinchi maydonga <code>-100...</code> ID yoki <code>@username</code> yozing, "
    "havolani esa oxirgi maydonga qo‘ying: "
    "<code>-1001234567890 | Kanal nomi | @username | https://t.me/+...</code>"
)


def normalize_channel_ref(value: str) -> tuple[str, str | None]:
    """Kanal/guruh havolasi, @username yoki chat ID dan Bot API uchun chat_id yasaydi.

    Qaytaradi: (chat_id, username). chat_id — raqamli ID satri yoki ``@username``.
    Tushunarsiz manzil yoki taklif havolasi (t.me/+...) uchun ValueError ko‘taradi.
    """
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Kanal havolasi yoki chat ID bo‘sh bo‘lishi mumkin emas.")
    if _NUMERIC_CHAT_ID_RE.fullmatch(raw):
        return raw, None

    lowered = raw.lower()
    if lowered.startswith("tg://resolve"):
        domain = str((parse_qs(urlparse(raw).query).get("domain") or [""])[0]).strip().lstrip("@")
        if _USERNAME_RE.fullmatch(domain):
            return f"@{domain}", domain
        raise ValueError("tg://resolve havolasida kanal username ko‘rsatilmagan.")
    if lowered.startswith("tg://"):
        raise ValueError("tg:// havolaning bu turi kanalni aniqlash uchun mos emas.")

    candidate = raw
    is_url = lowered.startswith(("http://", "https://", "t.me/", "telegram.me/", "telegram.dog/", "www.t.me/"))
    if is_url:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
        if (parsed.netloc or "").lower() not in _TME_HOSTS:
            raise ValueError("Faqat <code>t.me</code> havolalarini yuboring.")
        segments = [seg for seg in parsed.path.split("/") if seg]
        if segments and segments[0].lower() == "s" and len(segments) > 1:
            segments = segments[1:]  # t.me/s/<username> ko‘rinishi
        if not segments:
            raise ValueError(
                "Havolada kanal ko‘rsatilmagan: <code>https://t.me/username</code> ko‘rinishida bo‘lishi kerak."
            )
        first = segments[0]
        if first.startswith("+") or first.lower() == "joinchat":
            raise ValueError(_INVITE_LINK_ERROR)
        if first.lower() == "c" and len(segments) > 1 and segments[1].isdigit():
            return f"-100{segments[1]}", None
        if first.lower() in _TME_RESERVED_PATHS:
            raise ValueError("Bu havola kanalga tegishli emas.")
        candidate = first

    username = candidate.lstrip("@")
    if _USERNAME_RE.fullmatch(username):
        return f"@{username}", username
    raise ValueError(
        "Kanal manzilini tushunmadim. <code>@username</code>, <code>https://t.me/username</code> "
        "yoki <code>-100...</code> raqamli ID yuboring."
    )


def chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]
