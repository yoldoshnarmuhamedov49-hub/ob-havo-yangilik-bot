"""Sana, vaqt va vaqt mintaqalari bilan ishlash yordamchilari."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UZ_MONTHS = {
    1: "yanvar", 2: "fevral", 3: "mart", 4: "aprel", 5: "may", 6: "iyun",
    7: "iyul", 8: "avgust", 9: "sentabr", 10: "oktabr", 11: "noyabr", 12: "dekabr",
}
UZ_WEEKDAYS = {
    0: "dushanba", 1: "seshanba", 2: "chorshanba", 3: "payshanba",
    4: "juma", 5: "shanba", 6: "yakshanba",
}


def get_zone(name: str | None) -> ZoneInfo:
    """IANA vaqt mintaqasini qaytaradi; noto'g'ri bo'lsa Toshkentga qaytadi."""
    try:
        return ZoneInfo(name or "Asia/Tashkent")
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        try:
            return ZoneInfo("Asia/Tashkent")
        except Exception:
            return ZoneInfo("UTC")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_in_tz(tz_name: str | None) -> datetime:
    return datetime.now(get_zone(tz_name))


def iso_utc(dt: datetime | None = None) -> str:
    """UTC vaqtni ISO satr ko'rinishida qaytaradi."""
    dt = dt or now_utc()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_utc(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_local(value: str | None, tz_name: str | None) -> datetime | None:
    """API bergan mahalliy vaqt satrini vaqt mintaqali datetime ga aylantiradi."""
    if not value:
        return None
    try:
        naive = datetime.fromisoformat(str(value).replace("Z", ""))
    except (TypeError, ValueError):
        return None
    return naive.replace(tzinfo=get_zone(tz_name))


def local_iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def format_date_uz(value: date | datetime | str) -> str:
    """Masalan: 21-dekabr, dushanba."""
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    if isinstance(value, datetime):
        value = value.date()
    return f"{value.day}-{UZ_MONTHS.get(value.month, '')}, {UZ_WEEKDAYS.get(value.weekday(), '')}"


def format_short_date_uz(value: date | datetime | str) -> str:
    """Masalan: 21-dek."""
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    if isinstance(value, datetime):
        value = value.date()
    month = UZ_MONTHS.get(value.month, "")
    return f"{value.day}-{month[:3]}"


def format_time(dt: datetime | None, fmt: str = "%H:%M") -> str:
    if dt is None:
        return "—"
    return dt.strftime(fmt)


def relative_day_label(value: date, today: date) -> str:
    delta = (value - today).days
    if delta == 0:
        return "Bugun"
    if delta == 1:
        return "Ertaga"
    if delta == -1:
        return "Kecha"
    return format_date_uz(value)


def format_updated_time(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    return dt.strftime("%H:%M, %d.%m.%Y")


def date_range_days(start: date, count: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(count)]


def user_local_now(tz_name: str | None) -> datetime:
    return now_in_tz(tz_name)


def minutes_until(target: datetime, now: datetime) -> float:
    return (target - now).total_seconds() / 60.0


def is_same_local_day(ts: datetime, reference: datetime) -> bool:
    return ts.date() == reference.date()
