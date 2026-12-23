"""Administrator paneli: statistika, foydalanuvchilar, kanallar, xabar yuborish, sozlamalar,
yangiliklar, AI, API holati, adminlar, ma’lumotlar bazasi, loglar va tizim holati."""
from __future__ import annotations

import asyncio
import logging
import platform
import sys
from datetime import datetime, timezone
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.handlers.common import safe_answer, safe_edit
from bot.keyboards.admin import (
    admin_ai_edit_keyboard,
    admin_ai_keyboard,
    admin_admins_keyboard,
    admin_back_keyboard,
    admin_broadcast_confirm_keyboard,
    admin_channel_detail_keyboard,
    admin_channels_keyboard,
    admin_db_keyboard,
    admin_edit_back_keyboard,
    admin_main_keyboard,
    admin_news_detail_keyboard,
    admin_news_keyboard,
    admin_restore_confirm_keyboard,
    admin_roles_keyboard,
    admin_settings_keyboard,
    admin_user_detail_keyboard,
    admin_users_keyboard,
)
from bot.keyboards.main_menu import cancel_keyboard, main_menu_keyboard
from bot.states import AdminStates
from config import Settings
from database.db import Database
from database.repository import Repository
from services.news_service import NewsService
from utils.constants import (
    ALL_MENU_TEXTS,
    ASSIGNABLE_ROLE_CODES,
    BOT_SETTING_SPECS,
    BTN_ADMIN,
    BTN_CANCEL,
    NEWS_CATEGORIES,
    PERM_ADMINS,
    PERM_AI,
    PERM_ALERTS,
    PERM_API,
    PERM_BROADCAST,
    PERM_CHANNELS,
    PERM_DATABASE,
    PERM_LOGS,
    PERM_NEWS,
    PERM_SETTINGS,
    PERM_STATS,
    PERM_SYSTEM,
    PERM_USERS,
    PERM_WEATHER,
    ROLE_BY_CODE,
    SECTION_TITLES,
    SETTING_BY_KEY,
    SettingSpec,
    parse_bool,
    specs_for_section,
)
from utils.helpers import (
    esc,
    normalize_channel_ref,
    normalize_city_query,
    setting_display_value,
    truncate,
    validate_setting_value,
)
from utils.time_utils import get_zone, now_utc, parse_utc

logger = logging.getLogger(__name__)
router = Router(name="admin")

USERS_PAGE_SIZE = 8
LOGS_PAGE_SIZE = 10
DEFAULT_TZ = "Asia/Tashkent"

SECTION_PERMISSIONS: dict[str, str] = {
    "weather": PERM_WEATHER,
    "rain": PERM_WEATHER,
    "snow": PERM_WEATHER,
    "alerts": PERM_ALERTS,
    "news": PERM_NEWS,
    "all": PERM_SETTINGS,
}

AI_FIELD_LABELS: dict[str, str] = {
    "enabled": "Holat",
    "provider": "Provayder",
    "base_url": "Base URL",
    "model": "Model",
    "max_requests_per_day": "Kunlik limit",
    "temperature": "Temperature",
    "system_prompt": "Tizim ko‘rsatmasi",
}
AI_TEXT_FIELDS = ("provider", "base_url", "model", "max_requests_per_day", "temperature", "system_prompt")
ROLE_ICONS = {"owner": "👑", "super_admin": "🛡", "moderator": "🧑‍💼", "news_admin": "📰", "tech_admin": "🔧"}
PERMISSION_LABELS = {
    "stats": "statistika", "users": "foydalanuvchilar", "channels": "majburiy obuna", "broadcast": "ommaviy xabar",
    "weather": "ob-havo sozlamalari", "alerts": "ogohlantirishlar", "news": "yangiliklar", "ai": "AI",
    "api": "API holati", "admins": "adminlar", "database": "ma’lumotlar bazasi", "logs": "loglar",
    "settings": "umumiy sozlamalar", "system": "tizim holati",
}


# ---------------------------------------------------------------------------
# Yordamchi funksiyalar
# ---------------------------------------------------------------------------
def _fmt_dt(value: Any, tz_name: str = DEFAULT_TZ) -> str:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    else:
        dt = parse_utc(value)
    if dt is None:
        return "—"
    try:
        local = dt.astimezone(get_zone(tz_name))
    except Exception:
        local = dt
    return local.strftime("%d.%m.%Y %H:%M")


def _fmt_size(size_bytes: Any) -> str:
    try:
        size = float(size_bytes or 0)
    except (TypeError, ValueError):
        size = 0.0
    if size < 1024:
        return f"{int(size)} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _int_suffix(data: str | None, index: int = 2) -> int | None:
    parts = (data or "").split(":")
    if len(parts) <= index:
        return None
    try:
        return int(parts[index])
    except (TypeError, ValueError):
        return None


async def _require_cb(callback: CallbackQuery, repo: Repository, permission: str) -> bool:
    if await repo.has_permission(callback.from_user.id, permission):
        return True
    await callback.answer("⛔ Sizda bu amal uchun ruxsat yo‘q.", show_alert=True)
    return False


async def _safe_edit_text(callback: CallbackQuery, text: str, markup: Any = None) -> None:
    await safe_edit(callback, text, markup)


# ---------------------------------------------------------------------------
# Matnlar
# ---------------------------------------------------------------------------
def _admin_home_text(admin: dict[str, Any] | None, stats: dict[str, Any]) -> str:
    role = (admin or {}).get("role_name") or "Administrator"
    lines = [
        "🛠 <b>ADMINISTRATOR PANELI</b>",
        "",
        f"👤 Sizning rolingiz: <b>{esc(role)}</b>",
        f"👥 Jami foydalanuvchilar: <b>{stats.get('total_users', 0)}</b>",
        f"🆕 Bugun qo‘shilganlar: <b>{stats.get('new_today', 0)}</b>",
        f"🟢 Faol (7 kun): <b>{stats.get('active_users', 0)}</b>",
        f"📢 Majburiy kanallar: <b>{stats.get('required_channels', 0)}</b>",
        "",
        "Kerakli bo‘limni tanlang. Barcha amallar audit logiga yoziladi.",
    ]
    return "\n".join(lines)


def _stats_text(stats: dict[str, Any], system_counts: dict[str, int] | None = None) -> str:
    lines = [
        "📊 <b>BOT STATISTIKASI</b>",
        "",
        "<b>👥 Foydalanuvchilar:</b>",
        f"• Jami: <b>{stats.get('total_users', 0)}</b>",
        f"• Bugun yangi: <b>{stats.get('new_today', 0)}</b>",
        f"• Oxirgi 7 kunda: <b>{stats.get('new_week', 0)}</b>",
        f"• Oxirgi 30 kunda: <b>{stats.get('new_month', 0)}</b>",
        f"• Faol (7 kun): <b>{stats.get('active_users', 0)}</b>",
        f"• Bloklangan: <b>{stats.get('blocked_users', 0)}</b>",
        f"• Majburiy obunani bajarganlar: <b>{stats.get('subscribed_users', 0)}</b>",
        "",
        "<b>📍 Joylashuv va sozlamalar:</b>",
        f"• Turli shaharlar: <b>{stats.get('active_cities', 0)}</b>",
        f"• Majburiy kanallar: <b>{stats.get('required_channels', 0)}</b>",
        "",
        "<b>📨 Xabarlar va ogohlantirishlar:</b>",
        f"• Ommaviy xabarlar yuborilgan: <b>{stats.get('broadcast_messages', 0)}</b>",
        f"• Kunlik/kechki hisobotlar: <b>{stats.get('report_messages', 0)}</b>",
        f"• Xavfli hodisa ogohlantirishlari: <b>{stats.get('weather_alerts', 0)}</b>",
        f"• Yog‘ingarchilik ogohlantirishlari: <b>{stats.get('precip_alerts', 0)}</b>",
        f"   – Yomg‘ir: {stats.get('rain_alerts', 0)} · Qor: {stats.get('snow_alerts', 0)}",
        "",
        "<b>🔌 API:</b>",
        f"• So‘rovlar: <b>{stats.get('api_requests', 0)}</b>",
        f"• Xatolar: <b>{stats.get('api_errors', 0)}</b>",
    ]
    if system_counts:
        lines.append("")
        lines.append("<b>🗄 Jadvallar (yozuvlar):</b>")
        keys = ["users", "user_locations", "precipitation_events", "weather_alerts", "news_items", "admin_logs", "api_logs"]
        parts = [f"{k}: {system_counts.get(k, 0)}" for k in keys]
        lines.append("• " + " · ".join(parts))
    lines.append("")
    lines.append(f"🕒 Hisoblangan vaqt: {_fmt_dt(now_utc())}")
    return "\n".join(lines)


def _user_profile_text(profile: dict[str, Any], admin_info: dict[str, Any] | None) -> str:
    settings = profile.get("settings") or {}
    loc = profile.get("location") or {}
    uid = int(profile["user_id"])
    name = " ".join(p for p in (profile.get("first_name"), profile.get("last_name")) if p) or "Noma’lum"
    username = f"@{profile['username']}" if profile.get("username") else "—"
    lines = [
        f"👤 <b>Foydalanuvchi #{uid}</b>",
        "",
        f"🧾 Ism: <b>{esc(name)}</b>",
        f"🔗 Username: {esc(username)}",
        f"🌐 Til: {esc(profile.get('language_code') or '—')}",
        f"🚫 Holat: {'bloklangan' if int(profile.get('is_blocked') or 0) else 'faol'}",
        f"📅 Ro‘yxatdan o‘tgan: {_fmt_dt(profile.get('created_at'))}",
        f"🕒 Oxirgi faollik: {_fmt_dt(profile.get('last_seen_at'))}",
        "",
        "📍 <b>Joylashuv:</b>",
    ]
    if loc:
        lines.append(f"• {esc(loc.get('city_name'))}, {esc(loc.get('country') or '—')}")
        lines.append(f"• Koordinatalar: {float(loc.get('latitude', 0)):.3f}, {float(loc.get('longitude', 0)):.3f}")
        lines.append(f"• Vaqt mintaqasi: {esc(loc.get('timezone') or DEFAULT_TZ)}")
    else:
        lines.append("• Tanlanmagan")
    lines.extend(["", "⚙️ <b>Sozlamalar:</b>"])
    units = "Imperial" if settings.get("units") == "imperial" else "Metrik"
    lines.append(f"• Birliklar: {units} · Bildirishnomalar: {'✅' if parse_bool(settings.get('notify_enabled', 1)) else '❌'}")
    lines.append(
        f"• Yomg‘ir {'✅' if parse_bool(settings.get('rain_alerts', 1)) else '❌'} · "
        f"Qor {'✅' if parse_bool(settings.get('snow_alerts', 1)) else '❌'} · "
        f"Aralash {'✅' if parse_bool(settings.get('mixed_alerts', 1)) else '❌'} · "
        f"Momaqaldiroq {'✅' if parse_bool(settings.get('thunderstorm_alerts', 1)) else '❌'}"
    )
    lines.append(
        f"• Shamol {'✅' if parse_bool(settings.get('wind_alerts', 1)) else '❌'} · "
        f"Tuman {'✅' if parse_bool(settings.get('fog_alerts', 1)) else '❌'} · "
        f"Muzlash {'✅' if parse_bool(settings.get('freeze_alerts', 1)) else '❌'} · "
        f"Havo sifati {'✅' if parse_bool(settings.get('air_quality_alerts', 1)) else '❌'}"
    )
    lines.append(
        f"• Kunlik hisobot: {'✅' if parse_bool(settings.get('daily_report', 1)) else '❌'} {settings.get('daily_time', '07:00')} · "
        f"Kechki: {'✅' if parse_bool(settings.get('evening_report', 1)) else '❌'} {settings.get('evening_time', '20:00')}"
    )
    lines.append(f"• Yangiliklar: {'✅' if parse_bool(settings.get('news_alerts', 0)) else '❌'}")
    if admin_info:
        lines.append("")
        lines.append(f"🧑‍💼 Admin: ✅ ({esc(admin_info.get('role_name') or admin_info.get('role_code') or '')})")
    return "\n".join(lines)


def _channel_info_text(channel: dict[str, Any]) -> str:
    lines = [
        f"📢 <b>Majburiy obuna kanali #{channel.get('id')}</b>",
        "",
        f"🏷 Nomi: <b>{esc(channel.get('title') or '—')}</b>",
        f"🆔 Chat ID: <code>{esc(channel.get('chat_id') or '—')}</code>",
        f"🔗 Username: {esc('@' + str(channel.get('username')).lstrip('@') if channel.get('username') else '—')}",
        f"📨 Taklif havolasi: {esc(channel.get('invite_link') or '—')}",
        f"⚙️ Holat: {'✅ Yoqilgan' if int(channel.get('enabled') or 0) else '❌ O‘chirilgan'}",
        f"📅 Qo‘shilgan: {_fmt_dt(channel.get('created_at'))}",
        f"🔄 Yangilangan: {_fmt_dt(channel.get('updated_at'))}",
        "",
        "ℹ️ Obuna <code>getChatMember</code> orqali tekshiriladi. Bot kanalda administrator bo‘lishi kerak.",
    ]
    return "\n".join(lines)


def _news_source_info_text(source: dict[str, Any]) -> str:
    lines = [
        f"📰 <b>RSS manbasi #{source.get('id')}</b>",
        "",
        f"🏷 Nomi: <b>{esc(source.get('name') or '—')}</b>",
        f"🌐 URL: <code>{esc(source.get('url') or '—')}</code>",
        f"🗂 Turkum: {esc(NEWS_CATEGORIES.get(source.get('category') or '', source.get('category') or '—'))}",
        f"🗣 Til: {esc(source.get('language') or '—')}",
        f"⚙️ Holat: {'✅ Yoqilgan' if int(source.get('enabled') or 0) else '❌ O‘chirilgan'}",
        f"🔄 Yangilangan: {_fmt_dt(source.get('updated_at'))}",
    ]
    return "\n".join(lines)


def _ai_text(ai_settings: dict[str, Any], key_present: bool) -> str:
    enabled = "✅ Yoqilgan" if int(ai_settings.get("enabled") or 0) else "❌ O‘chirilgan"
    lines = [
        "🤖 <b>METEORA AI BOSHQARUVI</b>",
        "",
        f"🔌 Holat: <b>{enabled}</b>",
        f"🏷 Provayder: {esc(ai_settings.get('provider') or '—')}",
        f"🌐 Base URL: <code>{esc(ai_settings.get('base_url') or '—')}</code>",
        f"🧠 Model: <code>{esc(ai_settings.get('model') or '—')}</code>",
        f"📊 Kunlik so‘rov limiti (1 foydalanuvchiga): <b>{ai_settings.get('max_requests_per_day')}</b>",
        f"🌡 Temperature: <b>{ai_settings.get('temperature')}</b>",
        f"🔄 Yangilangan: {_fmt_dt(ai_settings.get('updated_at'))}",
        "",
        "<b>🔑 API kaliti:</b> " + (
            "✅ .env faylida mavjud (tashqi LLM ishlatiladi)" if key_present
            else "❌ .env faylida yo‘q — ichki o‘zbekcha ob-havo yordamchisi ishlaydi"
        ),
        "",
        "⚠️ <i>API kaliti xavfsizlik uchun hech qachon ko‘rsatilmaydi va faqat .env orqali o‘zgartiriladi.</i>",
        "",
        "<b>Tizim ko‘rsatmasi:</b>",
        f"<i>{esc(truncate(ai_settings.get('system_prompt') or '', 320))}</i>",
    ]
    return "\n".join(lines)


def _api_status_text(summary: dict[str, dict[str, Any]], errors: list[dict[str, Any]], settings: Settings) -> str:
    service_labels = {
        "forecast": "🌤 Open-Meteo prognoz",
        "geocoding": "🔍 Open-Meteo geokodlash",
        "reverse_geocoding": "📍 Teskari geokodlash (BigDataCloud)",
        "air_quality": "🌬 Open-Meteo havo sifati",
        "marine": "🌊 Open-Meteo dengiz to‘lqinlari",
        "rss": "📰 RSS yangilik manbalari",
        "translate": "🌐 Tarjima xizmati",
        "ai": "🤖 AI (LLM) xizmati",
    }
    lines = ["🔌 <b>API HOLATI (oxirgi 24 soat)</b>", ""]
    if not summary:
        lines.append("ℹ️ Hozircha API so‘rovlari qayd etilmagan.")
    else:
        for service, info in sorted(summary.items()):
            label = service_labels.get(service, service)
            total = int(info.get("total") or 0)
            errs = int(info.get("errors") or 0)
            status_icon = "✅" if errs == 0 else ("⚠️" if errs < total else "❌")
            lines.append(f"{status_icon} <b>{esc(label)}</b>")
            lines.append(f"   • So‘rovlar: {total} · Xatolar: {errs} · O‘rtacha: {info.get('avg_ms', 0)} ms")
            if info.get("last_success"):
                lines.append(f"   • Oxirgi muvaffaqiyat: {_fmt_dt(info.get('last_success'))}")
            if errs and info.get("last_error"):
                err_text = truncate(str(info.get("last_error_text") or "xato"), 90)
                lines.append(f"   • Oxirgi xato: {_fmt_dt(info.get('last_error'))} — <code>{esc(err_text)}</code>")
            lines.append("")
    if errors:
        lines.append("<b>⚠️ So‘nggi xatolar:</b>")
        for err in errors[:5]:
            lines.append(
                f"• [{_fmt_dt(err.get('created_at'))}] {esc(err.get('service') or '—')} "
                f"({esc(str(err.get('status_code') or '—'))}): {esc(truncate(str(err.get('error') or '—'), 100))}"
            )
        lines.append("")
    lines.extend(
        [
            "<b>ℹ️ Konfiguratsiya:</b>",
            "• Open-Meteo API kalit talab qilmaydi",
            f"• AI API kaliti: {'✅ .env da mavjud' if settings.ai_api_key else '❌ yo‘q (ichki rejim)'}",
            "• Maxfiy kalitlar hech qachon ko‘rsatilmaydi yoki logga yozilmaydi.",
        ]
    )
    return "\n".join(lines)


def _system_status_text(
    bot: Bot,
    db: Database,
    scheduler_manager: Any,
    started_at: datetime,
    counts: dict[str, int],
    db_info: dict[str, Any],
    settings: Settings,
) -> str:
    now = now_utc()
    uptime = now - started_at
    hours, rem = divmod(int(uptime.total_seconds()), 3600)
    minutes, seconds = divmod(rem, 60)
    sched = scheduler_manager.status() if scheduler_manager is not None else {}
    lines = [
        "🖥 <b>TIZIM HOLATI</b>",
        "",
        f"🤖 Bot: @{esc(getattr(bot, 'username', None) or '—')}",
        f"⏱ Ishlash vaqti: <b>{hours} soat {minutes} daqiqa {seconds} soniya</b>",
        f"🕒 Hozir (UTC): {_fmt_dt(now, 'UTC')}",
        f"🕒 Hozir (Toshkent): {_fmt_dt(now)}",
        f"🐍 Python: {esc(platform.python_version())} · {esc(sys.platform)}",
        "",
        "<b>🗄 Ma’lumotlar bazasi:</b>",
        f"• Hajmi: {_fmt_size(getattr(db, 'file_size', lambda: 0)())}",
        f"• Butunlik: {'✅ OK' if db_info.get('integrity') else '❌ Xatolik'}",
        f"• Foydalanuvchilar: {counts.get('users', 0)} · Joylashuvlar: {counts.get('user_locations', 0)}",
        f"• Yangiliklar: {counts.get('news_items', 0)} · Admin loglari: {counts.get('admin_logs', 0)}",
        f"• Kesh yozuvlari: {counts.get('weather_cache', 0)} · API loglari: {counts.get('api_logs', 0)}",
        "",
        "<b>⏰ Scheduler:</b>",
    ]
    if sched:
        lines.append(f"• Holat: {'✅ Ishlayapti' if sched.get('running') else '❌ To‘xtagan'}")
        lines.append(f"• Rejalashtirilgan vazifalar: {sched.get('jobs_count', 0)}")
        lines.append(f"• Shahar guruhlari: {sched.get('city_groups', 0)}")
        if sched.get("last_monitor_at"):
            lines.append(f"• Oxirgi monitoring: {_fmt_dt(sched.get('last_monitor_at'))}")
        if sched.get("last_news_at"):
            lines.append(f"• Oxirgi yangiliklar yig‘ish: {_fmt_dt(sched.get('last_news_at'))}")
        if sched.get("next_run_times"):
            parts = [f"{name}: {_fmt_dt(ts)}" for name, ts in list(sched["next_run_times"].items())[:6]]
            lines.append("• Keyingi ishga tushishlar: " + "; ".join(parts))
    else:
        lines.append("• Scheduler haqida ma’lumot mavjud emas")
    lines.extend(
        [
            "",
            f"🌐 Muhit: {esc(settings.env)}",
            "🔐 Maxfiy ma’lumotlar loglarda yashiriladi.",
        ]
    )
    return "\n".join(lines)


def _admin_detail_text(admin: dict[str, Any]) -> str:
    uid = int(admin["user_id"])
    name = " ".join(p for p in (admin.get("first_name"), admin.get("last_name")) if p) or "Noma’lum"
    perms = admin.get("permissions") or []
    perm_text = ", ".join(PERMISSION_LABELS.get(p, p) for p in perms) if "*" not in perms else "Barcha ruxsatlar"
    lines = [
        f"🧑‍💼 <b>Administrator #{uid}</b>",
        "",
        f"👤 Ism: <b>{esc(name)}</b>",
        f"🔗 Username: {esc('@' + admin['username'] if admin.get('username') else '—')}",
        f"🎭 Rol: <b>{esc(admin.get('role_name') or admin.get('role_code') or '—')}</b> (<code>{esc(admin.get('role_code') or '—')}</code>)",
        f"⚙️ Holat: {'✅ Faol' if int(admin.get('is_active') or 0) else '❌ O‘chirilgan'}",
        f"📅 Qo‘shilgan: {_fmt_dt(admin.get('created_at'))}",
        f"🔄 Yangilangan: {_fmt_dt(admin.get('updated_at'))}",
        "",
        f"🔑 Ruxsatlar: {esc(perm_text)}",
    ]
    if admin.get("role_code") == "owner":
        lines.append("")
        lines.append("👑 Asosiy administratorni o‘chirish yoki bloklash mumkin emas.")
    return "\n".join(lines)


def _roles_text(roles: list[dict[str, Any]]) -> str:
    lines = ["📋 <b>ADMIN ROLLARI</b>", ""]
    for role in roles:
        code = str(role.get("code") or "")
        icon = ROLE_ICONS.get(code, "🎭")
        perms = role.get("permissions") or []
        perm_text = "barcha ruxsatlar" if "*" in perms else ", ".join(PERMISSION_LABELS.get(p, p) for p in perms)
        lines.append(f"{icon} <b>{esc(role.get('name_uz') or code)}</b> (<code>{esc(code)}</code>)")
        lines.append(f"   {esc(perm_text)}")
    lines.append("")
    lines.append("Ruxsatlarni o‘zgartirish uchun bazadagi <code>admin_roles</code> jadvali ishlatiladi.")
    return "\n".join(lines)


def _logs_text(logs: list[dict[str, Any]], offset: int, total: int) -> str:
    lines = [f"📜 <b>ADMIN LOGLARI</b> ({offset + 1}–{min(offset + len(logs), total) if logs else 0} / {total})", ""]
    if not logs:
        lines.append("ℹ️ Hozircha loglar mavjud emas.")
        return "\n".join(lines)
    for entry in logs:
        time_text = _fmt_dt(entry.get("created_at"))
        lines.append(
            f"• <code>{time_text}</code> · <b>{esc(str(entry.get('admin_id')))}</b> · "
            f"<code>{esc(entry.get('action') or '—')}</code>"
        )
        details = str(entry.get("details") or "").strip()
        if details:
            lines.append(f"   {esc(truncate(details, 160))}")
    return "\n".join(lines)


def _logs_keyboard(offset: int, total: int) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    nav: list[InlineKeyboardButton] = []
    if offset > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"adm:logs:{max(0, offset - LOGS_PAGE_SIZE)}"))
    if offset + LOGS_PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"adm:logs:{offset + LOGS_PAGE_SIZE}"))
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton(text="⬅️ Orqaga", callback_data="adm:home"),
        InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="ui:home"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------------------
# Kirish
# ---------------------------------------------------------------------------
async def _send_admin_home(target: Message, repo: Repository, user_id: int) -> None:
    admin = await repo.get_admin(user_id)
    if not admin or int(admin.get("is_active") or 0) != 1:
        await safe_answer(target, "⛔ Bu bo‘lim faqat administratorlar uchun.")
        return
    stats = await repo.get_stats()
    await safe_answer(
        target,
        _admin_home_text(admin, stats),
        reply_markup=main_menu_keyboard(True),
    )
    await safe_answer(
        target,
        "🛠 Kerakli bo‘limni tanlang:",
        reply_markup=admin_main_keyboard(),
        disable_web_page_preview=True,
    )


@router.message(Command("admin"))
async def admin_command_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    await _send_admin_home(message, repo, message.from_user.id)


@router.message(F.text == BTN_ADMIN)
async def admin_button_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    await _send_admin_home(message, repo, message.from_user.id)


@router.callback_query(F.data == "adm:home")
async def admin_home_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    await state.clear()
    admin = await repo.get_admin(callback.from_user.id)
    if not admin or int(admin.get("is_active") or 0) != 1:
        await callback.answer("⛔ Sizda ruxsat yo‘q.", show_alert=True)
        return
    await callback.answer()
    stats = await repo.get_stats()
    await _safe_edit_text(callback, _admin_home_text(admin, stats), admin_main_keyboard())


@router.callback_query(F.data == "adm:cancel")
async def admin_cancel_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    await state.clear()
    admin = await repo.get_admin(callback.from_user.id)
    if not admin or int(admin.get("is_active") or 0) != 1:
        await callback.answer("⛔ Sizda ruxsat yo‘q.", show_alert=True)
        return
    await callback.answer("Bekor qilindi")
    stats = await repo.get_stats()
    await _safe_edit_text(callback, _admin_home_text(admin, stats), admin_main_keyboard())


# ---------------------------------------------------------------------------
# Statistika
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "adm:stats")
async def admin_stats_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_STATS):
        return
    await callback.answer()
    stats = await repo.get_stats()
    counts = await repo.get_system_counts()
    await _safe_edit_text(callback, _stats_text(stats, counts), admin_back_keyboard())


# ---------------------------------------------------------------------------
# Foydalanuvchilar
# ---------------------------------------------------------------------------
async def _render_users(callback: CallbackQuery, repo: Repository, offset: int) -> None:
    offset = max(0, offset)
    total = await repo.count_users()
    users = await repo.list_users(offset=offset, limit=USERS_PAGE_SIZE)
    lines = [
        "👥 <b>FOYDALANUVCHILAR</b>",
        f"Jami: <b>{total}</b> · Sahifa: {offset // USERS_PAGE_SIZE + 1}",
        "",
        "Foydalanuvchini tanlang yoki ismi/username bo‘yicha qidiring.",
    ]
    await _safe_edit_text(callback, "\n".join(lines), admin_users_keyboard(users, offset, total, USERS_PAGE_SIZE))


@router.callback_query(F.data.startswith("adm:users:"))
async def admin_users_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_USERS):
        return
    await callback.answer()
    offset = _int_suffix(callback.data, 2) or 0
    await _render_users(callback, repo, offset)


@router.callback_query(F.data.startswith("adm:user:"))
async def admin_user_detail_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_USERS):
        return
    uid = _int_suffix(callback.data, 2)
    if uid is None:
        await callback.answer("Noto‘g‘ri foydalanuvchi.", show_alert=True)
        return
    profile = await repo.get_user_profile(uid)
    if not profile:
        await callback.answer("Foydalanuvchi topilmadi.", show_alert=True)
        return
    await callback.answer()
    admin_info = await repo.get_admin(uid)
    is_admin = bool(admin_info and int(admin_info.get("is_active") or 0) == 1)
    await _safe_edit_text(
        callback,
        _user_profile_text(profile, admin_info),
        admin_user_detail_keyboard(uid, bool(int(profile.get("is_blocked") or 0)), is_admin),
    )


@router.callback_query(F.data.startswith("adm:ublock:"))
async def admin_user_block_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_USERS):
        return
    uid = _int_suffix(callback.data, 2)
    if uid is None:
        await callback.answer("Noto‘g‘ri foydalanuvchi.", show_alert=True)
        return
    user = await repo.get_user(uid)
    if not user:
        await callback.answer("Foydalanuvchi topilmadi.", show_alert=True)
        return
    new_blocked = not bool(int(user.get("is_blocked") or 0))
    await repo.set_user_blocked(uid, new_blocked)
    await repo.log_admin(callback.from_user.id, "user.block" if new_blocked else "user.unblock", f"user_id={uid}")
    await callback.answer("🚫 Bloklandi" if new_blocked else "✅ Blokdan chiqarildi")
    profile = await repo.get_user_profile(uid)
    if profile:
        admin_info = await repo.get_admin(uid)
        await _safe_edit_text(
            callback,
            _user_profile_text(profile, admin_info),
            admin_user_detail_keyboard(uid, new_blocked, bool(admin_info and int(admin_info.get("is_active") or 0) == 1)),
        )


@router.callback_query(F.data.startswith("adm:umsg:"))
async def admin_user_message_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_USERS):
        return
    uid = _int_suffix(callback.data, 2)
    if uid is None:
        await callback.answer("Noto‘g‘ri foydalanuvchi.", show_alert=True)
        return
    user = await repo.get_user(uid)
    if not user:
        await callback.answer("Foydalanuvchi topilmadi.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="user_direct_msg", target_user_id=uid)
    await callback.answer()
    await safe_answer(
        callback.message,
        f"✉️ <b>Shaxsiy xabar yuborish</b>\n\n"
        f"Qabul qiluvchi: <b>{esc(user.get('first_name') or str(uid))}</b> (<code>{uid}</code>)\n\n"
        "Yubormoqchi bo‘lgan matningizni kiriting:",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data == "adm:usearch")
async def admin_user_search_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_USERS):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="user_search")
    await callback.answer()
    await safe_answer(
        callback.message,
        "🔍 <b>Foydalanuvchini qidirish</b>\n\nIsm, familiya yoki username ning bir qismini yozing (masalan: <code>Ali</code> yoki <code>ali_99</code>).",
        reply_markup=cancel_keyboard(),
    )


# ---------------------------------------------------------------------------
# Majburiy obuna kanallari
# ---------------------------------------------------------------------------
async def _render_channels(callback: CallbackQuery, repo: Repository) -> None:
    channels = await repo.list_required_channels()
    lines = [
        "📢 <b>MAJBURIY OBUNA KANALLARI</b>",
        "",
        f"Jami kanallar: <b>{len(channels)}</b> · Yoqilgan: <b>{sum(1 for c in channels if int(c.get('enabled') or 0))}</b>",
        "",
    ]
    if not channels:
        lines.append("ℹ️ Hozircha majburiy kanal qo‘shilmagan. «➕ Kanal qo‘shish» tugmasini bosing.")
    else:
        lines.append("Kanalni boshqarish uchun tegishli tugmalardan foydalaning.")
    lines.append("")
    lines.append("⚠️ Bot qo‘shilgan har bir kanalda administrator huquqiga ega bo‘lishi shart.")
    await _safe_edit_text(callback, "\n".join(lines), admin_channels_keyboard(channels))


@router.callback_query(F.data == "adm:channels")
async def admin_channels_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    await callback.answer()
    await _render_channels(callback, repo)


@router.callback_query(F.data.startswith("adm:chinfo:"))
async def admin_channel_info_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    cid = _int_suffix(callback.data, 2)
    channel = await repo.get_required_channel(cid) if cid is not None else None
    if not channel:
        await callback.answer("Kanal topilmadi.", show_alert=True)
        return
    await callback.answer()
    await _safe_edit_text(callback, _channel_info_text(channel), admin_channel_detail_keyboard(int(channel["id"])))


@router.callback_query(F.data.startswith("adm:chedit:"))
async def admin_channel_edit_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    cid = _int_suffix(callback.data, 2)
    channel = await repo.get_required_channel(cid) if cid is not None else None
    if not channel:
        await callback.answer("Kanal topilmadi.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="channel_edit", channel_id=int(channel["id"]))
    await callback.answer()
    await safe_answer(
        callback.message,
        f"✏️ <b>Kanalni tahrirlash #{channel['id']}</b>\n\n"
        f"Joriy: <code>{esc(channel.get('chat_id') or '')} | {esc(channel.get('title') or '')} | "
        f"{esc('@' + str(channel['username']).lstrip('@') if channel.get('username') else '')} | "
        f"{esc(channel.get('invite_link') or '')}</code>\n\n"
        "Yangi qiymatni havola, <code>@username</code>, <code>-100...</code> ID yoki to‘liq formatda yuboring:\n"
        "<code>chat_id | nomi | @username | taklif havolasi</code>",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data.startswith("adm:chtog:"))
async def admin_channel_toggle_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    cid = _int_suffix(callback.data, 2)
    if cid is None:
        await callback.answer("Kanal topilmadi.", show_alert=True)
        return
    try:
        enabled = await repo.toggle_required_channel(cid)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await repo.log_admin(callback.from_user.id, "channel.toggle", f"channel_id={cid}, enabled={enabled}")
    await callback.answer("✅ Yoqildi" if enabled else "❌ O‘chirildi")
    await _render_channels(callback, repo)
    # Obuna keshi majburiy kanallar ro‘yxati o‘zgarganda avtomatik yangilanadi.


@router.callback_query(F.data.startswith("adm:chdel:"))
async def admin_channel_delete_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    cid = _int_suffix(callback.data, 2)
    if cid is None:
        await callback.answer("Kanal topilmadi.", show_alert=True)
        return
    channel = await repo.get_required_channel(cid)
    if not channel:
        await callback.answer("Kanal topilmadi.", show_alert=True)
        return
    await repo.delete_required_channel(cid)
    await repo.log_admin(callback.from_user.id, "channel.delete", f"channel_id={cid}, chat_id={channel.get('chat_id')}")
    await callback.answer("🗑 Kanal o‘chirildi")
    await _render_channels(callback, repo)


@router.callback_query(F.data == "adm:chadd")
async def admin_channel_add_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_CHANNELS):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="channel_add")
    await callback.answer()
    await safe_answer(
        callback.message,
        "➕ <b>Yangi majburiy kanal qo‘shish</b>\n\n"
        "Quyidagilardan birini yuboring:\n"
        "• Kanal/guruh havolasi: <code>https://t.me/meteora_news</code>\n"
        "• Username: <code>@meteora_news</code>\n"
        "• Raqamli ID: <code>-1001234567890</code>\n"
        "• To‘liq format: <code>chat_id | nomi | @username | taklif havolasi</code>\n\n"
        "Misol: <code>-1001234567890 | Meteora yangiliklari | @meteora_news | https://t.me/+abc</code>\n\n"
        "⚠️ Bot kanalda administrator bo‘lishi shart.\n"
        "ℹ️ Yopiq kanal/guruh uchun <code>t.me/+...</code> taklif havolasi emas, <code>-100...</code> raqamli ID "
        "yoki kanaldagi post havolasi (<code>https://t.me/c/1234567890/45</code>) kerak bo‘ladi.",
        reply_markup=cancel_keyboard(),
    )


# ---------------------------------------------------------------------------
# Ommaviy xabar
# ---------------------------------------------------------------------------
def _parse_broadcast_content(raw_text: str) -> tuple[str, list[dict[str, str]]]:
    """Ommaviy xabar oxiridagi [[Matn | https://havola]] tugma satrlarini ajratadi."""
    text_lines: list[str] = []
    buttons: list[dict[str, str]] = []
    for line in (raw_text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("[[") and stripped.endswith("]]") and "|" in stripped:
            inner = stripped[2:-2]
            label, url = [part.strip() for part in inner.split("|", 1)]
            if label and url.startswith(("http://", "https://")):
                buttons.append({"text": label[:60], "url": url[:500]})
                continue
        text_lines.append(line)
    return "\n".join(text_lines).strip(), buttons


def _build_broadcast_markup(buttons: list[dict[str, str]] | None) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    rows = [[InlineKeyboardButton(text=b["text"], url=b["url"])] for b in buttons if b.get("text") and b.get("url")]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


@router.callback_query(F.data == "adm:bcast")
async def admin_broadcast_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_BROADCAST):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="broadcast")
    await callback.answer()
    await safe_answer(
        callback.message,
        "📨 <b>OMMAVIY XABAR</b>\n\n"
        "Yubormoqchi bo‘lgan matningizni, rasm yoki videoni (izohi bilan) yuboring. "
        "HTML teglardan foydalanishingiz mumkin: <code>&lt;b&gt;qalin&lt;/b&gt;</code>, <code>&lt;i&gt;kursiv&lt;/i&gt;</code>.\n\n"
        "Ixtiyoriy havola tugmasi qo‘shish uchun alohida qatorga yozing:\n"
        "<code>[[Batafsil | https://example.com]]</code>\n\n"
        "Xabar bloklamagan barcha foydalanuvchilarga yuboriladi. Yuborishdan oldin tasdiqlash so‘raladi.",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data == "adm:bcastconfirm")
async def admin_broadcast_confirm_callback(callback: CallbackQuery, state: Any, repo: Repository, bot: Bot) -> None:
    if not await _require_cb(callback, repo, PERM_BROADCAST):
        return
    data = await state.get_data()
    if data.get("action") != "broadcast" or data.get("bcast_type") not in ("text", "photo", "video"):
        await callback.answer("Tasdiqlash uchun faol xabar topilmadi.", show_alert=True)
        return
    await callback.answer("📤 Yuborish boshlandi...")
    await state.clear()
    content_type = str(data["bcast_type"])
    text = str(data.get("bcast_text") or "")
    file_id = data.get("bcast_file_id")
    buttons = list(data.get("bcast_buttons") or [])
    markup = _build_broadcast_markup(buttons)
    admin_id = callback.from_user.id
    broadcast_id = await repo.create_broadcast(
        admin_id,
        content_type,
        text,
        file_id if content_type in ("photo", "video") else None,
        buttons,
    )
    recipients = await repo.get_broadcast_recipients()
    if not recipients:
        await repo.update_broadcast_status(broadcast_id, "done", 0, 0, completed=True)
        await _safe_edit_text(callback, "ℹ️ Yuborish uchun foydalanuvchilar mavjud emas.", admin_back_keyboard())
        return
    sent = 0
    failed = 0
    try:
        for idx, uid in enumerate(recipients, start=1):
            ok = False
            for attempt in range(2):
                try:
                    if content_type == "photo" and file_id:
                        await bot.send_photo(chat_id=uid, photo=file_id, caption=text or None, parse_mode="HTML", reply_markup=markup)
                    elif content_type == "video" and file_id:
                        await bot.send_video(chat_id=uid, video=file_id, caption=text or None, parse_mode="HTML", reply_markup=markup)
                    else:
                        await bot.send_message(chat_id=uid, text=text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
                    ok = True
                    break
                except TelegramRetryAfter as exc:
                    wait = getattr(exc, "retry_after", 1)
                    wait_seconds = wait.total_seconds() if hasattr(wait, "total_seconds") else float(wait or 1)
                    await asyncio.sleep(min(max(wait_seconds, 0.5), 30.0))
                except TelegramForbiddenError:
                    await repo.set_user_blocked(uid, True)
                    break
                except TelegramBadRequest as exc:
                    if "blocked" in str(exc).lower() or "chat not found" in str(exc).lower() or "deactivated" in str(exc).lower():
                        await repo.set_user_blocked(uid, True)
                    break
                except Exception as exc:  # pragma: no cover - himoya
                    logger.warning("Ommaviy xabar yuborishda xato (%s): %s", uid, type(exc).__name__)
                    if attempt == 0:
                        await asyncio.sleep(0.5)
                        continue
                    break
            if ok:
                sent += 1
            else:
                failed += 1
            if idx % 20 == 0 or idx == len(recipients):
                await repo.update_broadcast_status(broadcast_id, "sending", sent, failed, completed=idx == len(recipients))
                if idx % 20 == 0:
                    try:
                        await callback.message.edit_text(
                            f"📤 <b>Ommaviy xabar yuborilmoqda...</b>\n\n"
                            f"Jarayon: {idx}/{len(recipients)}\n"
                            f"✅ Yuborildi: {sent} · ❌ Xatolik: {failed}",
                        )
                    except Exception:
                        pass
            await asyncio.sleep(0.04)
    except Exception as exc:  # pragma: no cover - himoya
        logger.exception("Ommaviy xabar jarayonida kutilmagan xato: %s", type(exc).__name__)
        await repo.update_broadcast_status(broadcast_id, "failed", sent, failed, completed=True)
    else:
        await repo.update_broadcast_status(broadcast_id, "done", sent, failed, completed=True)
    await repo.log_admin(admin_id, "broadcast.send", f"broadcast_id={broadcast_id}, sent={sent}, failed={failed}, total={len(recipients)}")
    result_text = (
        "✅ <b>Ommaviy xabar yuborish yakunlandi</b>\n\n"
        f"📨 Jami oluvchilar: <b>{len(recipients)}</b>\n"
        f"✅ Muvaffaqiyatli: <b>{sent}</b>\n"
        f"❌ Xatolik: <b>{failed}</b>\n"
        f"🆔 Xabar ID: <code>{broadcast_id}</code>"
    )
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await safe_answer(callback.message, result_text, reply_markup=admin_back_keyboard())


# ---------------------------------------------------------------------------
# Bot sozlamalari
# ---------------------------------------------------------------------------
def _settings_section_text(section: str, specs: list[SettingSpec], raw: dict[str, Any]) -> str:
    title = SECTION_TITLES.get(section, "🧩 Barcha sozlamalar")
    lines = [f"<b>{esc(title)}</b>", "", "Sozlamani o‘zgartirish uchun tugmani bosing:", ""]
    for spec in specs:
        value = raw.get(spec.key, spec.default)
        display = setting_display_value(spec, value)
        lines.append(f"• <b>{esc(spec.label)}</b>: <code>{esc(display)}</code>")
    lines.append("")
    lines.append("<i>O‘zgartirishlar keyingi tekshiruvlardan boshlab kuchga kiradi.</i>")
    return "\n".join(lines)


@router.callback_query(F.data.startswith("adm:sec:"))
async def admin_settings_section_callback(callback: CallbackQuery, repo: Repository) -> None:
    section = (callback.data or "").split(":", 2)[2] if callback.data else ""
    permission = SECTION_PERMISSIONS.get(section)
    if permission is None:
        await callback.answer("Bo‘lim topilmadi.", show_alert=True)
        return
    if not await _require_cb(callback, repo, permission):
        return
    await callback.answer()
    specs = list(BOT_SETTING_SPECS) if section == "all" else specs_for_section(section)
    raw = await repo.get_raw_bot_settings()
    title = SECTION_TITLES.get(section, "🧩 Barcha sozlamalar")
    await _safe_edit_text(
        callback,
        _settings_section_text(section, specs, raw),
        admin_settings_keyboard(title, specs, raw, "adm:home"),
    )


@router.callback_query(F.data.startswith("adm:set:"))
async def admin_setting_edit_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    key = (callback.data or "").split(":", 2)[2] if callback.data else ""
    spec = SETTING_BY_KEY.get(key)
    if spec is None:
        await callback.answer("Sozlama topilmadi.", show_alert=True)
        return
    needed = SECTION_PERMISSIONS.get(spec.section, PERM_SETTINGS)
    if not await _require_cb(callback, repo, needed):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="setting", key=spec.key)
    raw = await repo.get_raw_bot_settings()
    current = raw.get(spec.key, spec.default)
    await callback.answer()
    if spec.kind == "bool":
        hint = "Qiymatni <code>1</code> (yoqish) yoki <code>0</code> (o‘chirish) ko‘rinishida yuboring."
    elif spec.kind == "int":
        hint = f"Butun son yuboring ({spec.min_value} – {spec.max_value})."
    elif spec.kind == "float":
        hint = f"Son yuboring ({spec.min_value} – {spec.max_value}), kasr qismi nuqta yoki vergul bilan."
    elif spec.kind == "time":
        hint = "Vaqtni <code>HH:MM</code> formatida yuboring (masalan, <code>07:30</code>)."
    else:
        hint = "Vergul bilan ajratilgan butun sonlarni yuboring (masalan, <code>180,120,60,0</code>)."
    back_section = spec.section if spec.section in SECTION_PERMISSIONS else "all"
    await safe_answer(
        callback.message,
        f"⚙️ <b>{esc(spec.label)}</b>\n\n"
        f"Joriy qiymat: <code>{esc(str(current))}</code>\n"
        f"{hint}",
        reply_markup=admin_edit_back_keyboard(f"adm:sec:{back_section}"),
    )


# ---------------------------------------------------------------------------
# Yangiliklar boshqaruvi
# ---------------------------------------------------------------------------
async def _render_news_admin(callback: CallbackQuery, repo: Repository) -> None:
    sources = await repo.list_news_sources()
    total_items = await repo.count_news_items()
    untranslated = len(await repo.get_untranslated_news(limit=200))
    bot_settings = await repo.get_bot_settings()
    news_enabled = bool(parse_bool(bot_settings.get("news_enabled", 1)))
    lines = [
        "📰 <b>YANGILIKLAR BOSHQARUVI</b>",
        "",
        f"⚙️ Bo‘lim holati: <b>{'✅ Yoqilgan' if news_enabled else '❌ O‘chirilgan'}</b>",
        f"📡 RSS manbalari: <b>{len(sources)}</b> (yoqilgan: {sum(1 for s in sources if int(s.get('enabled') or 0))})",
        f"🗞 Saqlangan yangiliklar: <b>{total_items}</b>",
        f"🌐 Tarjima kutilayotganlar: <b>{untranslated}</b>",
        "",
        "Manbani boshqarish uchun tugmalardan foydalaning. Yangi manbalar faqat ishonchli RSS tasmasi bo‘lishi kerak.",
    ]
    await _safe_edit_text(callback, "\n".join(lines), admin_news_keyboard(sources, news_enabled=news_enabled))


@router.callback_query(F.data == "adm:newstog")
async def admin_news_section_toggle_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    bot_settings = await repo.get_bot_settings()
    new_val = 0 if parse_bool(bot_settings.get("news_enabled", 1)) else 1
    await repo.set_bot_setting("news_enabled", new_val, callback.from_user.id)
    await repo.log_admin(callback.from_user.id, "news.toggle_section", f"enabled={new_val}")
    await callback.answer("✅ Yangiliklar yoqildi" if new_val else "❌ Yangiliklar o‘chirildi")
    await _render_news_admin(callback, repo)


@router.callback_query(F.data == "adm:nsend")
async def admin_news_manual_send_callback(callback: CallbackQuery, repo: Repository, news_service: NewsService) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    items = await repo.get_news_items(category=None, limit=1)
    if not items:
        await callback.answer("Yuborish uchun bazada yangilik yo‘q.", show_alert=True)
        return
    await callback.answer("📤 So‘nggi yangilik obunachilarga yuborilmoqda...")
    item_id = int(items[0]["id"])
    sent = await news_service.deliver_new_items([item_id], per_user_limit=1)
    await repo.log_admin(callback.from_user.id, "news.manual_send", f"news_id={item_id}, sent={sent}")
    await safe_answer(
        callback.message,
        f"📤 <b>Qo‘lda yuborish yakunlandi</b>\n\n📰 Yangilik ID: <code>{item_id}</code>\n✅ Yuborildi: <b>{sent}</b> ta obunachiga",
        reply_markup=admin_back_keyboard("adm:news"),
    )


@router.callback_query(F.data == "adm:news")
async def admin_news_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    await callback.answer()
    await _render_news_admin(callback, repo)


@router.callback_query(F.data.startswith("adm:ninfo:"))
async def admin_news_info_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    sid = _int_suffix(callback.data, 2)
    source = await repo.get_news_source(sid) if sid is not None else None
    if not source:
        await callback.answer("Manba topilmadi.", show_alert=True)
        return
    await callback.answer()
    await _safe_edit_text(callback, _news_source_info_text(source), admin_news_detail_keyboard(int(source["id"])))


@router.callback_query(F.data.startswith("adm:nedit:"))
async def admin_news_edit_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    sid = _int_suffix(callback.data, 2)
    source = await repo.get_news_source(sid) if sid is not None else None
    if not source:
        await callback.answer("Manba topilmadi.", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="news_edit", source_id=int(source["id"]))
    await callback.answer()
    await safe_answer(
        callback.message,
        f"✏️ <b>RSS manbani tahrirlash #{source['id']}</b>\n\n"
        f"Joriy: <code>{esc(source.get('name') or '')} | {esc(source.get('url') or '')} | "
        f"{esc(source.get('category') or '')} | {esc(source.get('language') or 'en')}</code>\n\n"
        "Yangi qiymatni quyidagi formatda yuboring:\n"
        "<code>nomi | rss_url | turkum | til</code>",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data.startswith("adm:ntog:"))
async def admin_news_toggle_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    sid = _int_suffix(callback.data, 2)
    source = await repo.get_news_source(sid) if sid is not None else None
    if not source:
        await callback.answer("Manba topilmadi.", show_alert=True)
        return
    new_enabled = 0 if int(source.get("enabled") or 0) else 1
    await repo.update_news_source(int(source["id"]), enabled=new_enabled)
    await repo.log_admin(callback.from_user.id, "news_source.toggle", f"source_id={sid}, enabled={new_enabled}")
    await callback.answer("✅ Yoqildi" if new_enabled else "❌ O‘chirildi")
    await _render_news_admin(callback, repo)


@router.callback_query(F.data.startswith("adm:ndel:"))
async def admin_news_delete_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    sid = _int_suffix(callback.data, 2)
    source = await repo.get_news_source(sid) if sid is not None else None
    if not source:
        await callback.answer("Manba topilmadi.", show_alert=True)
        return
    await repo.delete_news_source(int(source["id"]))
    await repo.log_admin(callback.from_user.id, "news_source.delete", f"source_id={sid}, name={source.get('name')}")
    await callback.answer("🗑 Manba o‘chirildi")
    await _render_news_admin(callback, repo)


@router.callback_query(F.data == "adm:nadd")
async def admin_news_add_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="news_add")
    await callback.answer()
    cats = ", ".join(f"{key} ({label})" for key, label in NEWS_CATEGORIES.items())
    await safe_answer(
        callback.message,
        "➕ <b>Yangi RSS manba qo‘shish</b>\n\n"
        "Quyidagi ko‘rinishda yuboring:\n"
        "<code>nomi | rss_url | turkum | til</code>\n\n"
        f"Turkumlar: {esc(cats)}\n"
        "Til: <code>uz</code>, <code>en</code> yoki <code>ru</code> (standart: <code>en</code>).\n\n"
        "Misol: <code>Reuters World | https://example.com/rss | world | en</code>",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data == "adm:nfetch")
async def admin_news_fetch_callback(callback: CallbackQuery, repo: Repository, news_service: NewsService) -> None:
    if not await _require_cb(callback, repo, PERM_NEWS):
        return
    await callback.answer("🔄 Yangiliklar yig‘ilmoqda...")
    try:
        result = await news_service.fetch_all(deliver=False)
    except Exception as exc:  # pragma: no cover - himoya
        logger.warning("Admin orqali yangilik yig‘ishda xato: %s", type(exc).__name__)
        await callback.answer("Yangilik yig‘ishda xatolik yuz berdi.", show_alert=True)
        return
    await repo.log_admin(
        callback.from_user.id,
        "news.fetch",
        f"new={result.get('new')}, translated={result.get('translated')}, errors={len(result.get('errors') or [])}",
    )
    await _render_news_admin(callback, repo)
    await safe_answer(
        callback.message,
        "✅ <b>Yangiliklar yangilandi</b>\n\n"
        f"📡 Manbalar: {result.get('sources', 0)}\n"
        f"🆕 Yangi materiallar: {result.get('new', 0)}\n"
        f"🌐 Tarjima qilinganlar: {result.get('translated', 0)}\n"
        f"⚠️ Xatoli manbalar: {len(result.get('errors') or [])}",
    )


# ---------------------------------------------------------------------------
# AI boshqaruvi
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "adm:ai")
async def admin_ai_callback(callback: CallbackQuery, state: Any, repo: Repository, settings: Settings) -> None:
    if not await _require_cb(callback, repo, PERM_AI):
        return
    await state.clear()
    await callback.answer()
    ai_settings = await repo.get_ai_settings()
    await _safe_edit_text(
        callback,
        _ai_text(ai_settings, bool(settings.ai_api_key)),
        admin_ai_keyboard(ai_settings, bool(settings.ai_api_key)),
    )


@router.callback_query(F.data.startswith("adm:aiedit:"))
async def admin_ai_edit_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_AI):
        return
    field = (callback.data or "").split(":", 2)[2] if callback.data else ""
    if field not in AI_FIELD_LABELS:
        await callback.answer("Maydon topilmadi.", show_alert=True)
        return
    await callback.answer()
    if field == "enabled":
        await state.clear()
        await safe_answer(
            callback.message,
            "🔌 <b>Meteora AI holati</b>\n\nTashqi LLM va ichki yordamchini yoqish yoki o‘chirish:",
            reply_markup=admin_ai_edit_keyboard("enabled"),
        )
        return
    if field not in AI_TEXT_FIELDS:
        await callback.answer("Bu maydonni tahrirlash mumkin emas.", show_alert=True)
        return
    ai_settings = await repo.get_ai_settings()
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="ai_field", field=field)
    hints = {
        "provider": "Provayder nomi (masalan: <code>openai</code>).",
        "base_url": "OpenAI-mos API manzili, <code>http://</code> yoki <code>https://</code> bilan.",
        "model": "Model nomi (masalan: <code>gpt-4o-mini</code>).",
        "max_requests_per_day": "1 dan 10000 gacha butun son.",
        "temperature": "0.0 dan 2.0 gacha son (masalan, <code>0.3</code>).",
        "system_prompt": "AI uchun o‘zbekcha tizim ko‘rsatmasi (kamida 10 belgi).",
    }
    await safe_answer(
        callback.message,
        f"✏️ <b>{esc(AI_FIELD_LABELS[field])}</b>\n\n"
        f"Joriy qiymat: <code>{esc(str(ai_settings.get(field) or '—')[:600])}</code>\n\n"
        f"{hints.get(field, '')}",
        reply_markup=admin_edit_back_keyboard("adm:ai"),
    )


@router.callback_query(F.data.startswith("adm:aiset:"))
async def admin_ai_toggle_callback(
    callback: CallbackQuery, state: Any, repo: Repository, settings: Settings
) -> None:
    if not await _require_cb(callback, repo, PERM_AI):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 4 or parts[2] != "enabled" or parts[3] not in ("0", "1"):
        await callback.answer("Noto‘g‘ri qiymat.", show_alert=True)
        return
    value = int(parts[3])
    await state.clear()
    await repo.update_ai_settings(updated_by=callback.from_user.id, enabled=value)
    await repo.log_admin(callback.from_user.id, "ai.enabled", f"enabled={value}")
    await callback.answer("✅ AI yoqildi" if value else "❌ AI o‘chirildi")
    ai_settings = await repo.get_ai_settings()
    await _safe_edit_text(
        callback,
        _ai_text(ai_settings, bool(settings.ai_api_key)),
        admin_ai_keyboard(ai_settings, bool(settings.ai_api_key)),
    )


# ---------------------------------------------------------------------------
# API holati
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "adm:api")
async def admin_api_callback(callback: CallbackQuery, repo: Repository, settings: Settings) -> None:
    if not await _require_cb(callback, repo, PERM_API):
        return
    await callback.answer()
    summary = await repo.get_api_summary(hours=24)
    errors = await repo.get_recent_api_errors(limit=5)
    await _safe_edit_text(callback, _api_status_text(summary, errors, settings), admin_back_keyboard())


# ---------------------------------------------------------------------------
# Adminlar va rollar
# ---------------------------------------------------------------------------
async def _render_admins(callback: CallbackQuery, repo: Repository) -> None:
    admins = await repo.list_admins()
    lines = [
        "🧑‍💼 <b>ADMINLAR</b>",
        "",
        f"Jami: <b>{len(admins)}</b> · Faol: <b>{sum(1 for a in admins if int(a.get('is_active') or 0))}</b>",
        "",
        "Adminni tanlab rolini o‘zgartiring, bloklang yoki ro‘yxatdan o‘chiring. Owner himoyalangan.",
    ]
    await _safe_edit_text(callback, "\n".join(lines), admin_admins_keyboard(admins))


@router.callback_query(F.data == "adm:admins")
async def admin_admins_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    await state.clear()
    await callback.answer()
    await _render_admins(callback, repo)


@router.callback_query(F.data.startswith("adm:adinfo:"))
async def admin_admin_info_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    uid = _int_suffix(callback.data, 2)
    admin = await repo.get_admin(uid) if uid is not None else None
    if not admin:
        await callback.answer("Administrator topilmadi.", show_alert=True)
        return
    await callback.answer()
    await _safe_edit_text(callback, _admin_detail_text(admin), admin_back_keyboard("adm:admins"))


@router.callback_query(F.data.startswith("adm:admtog:"))
async def admin_admin_toggle_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    uid = _int_suffix(callback.data, 2)
    if uid is None:
        await callback.answer("Administrator topilmadi.", show_alert=True)
        return
    try:
        active = await repo.toggle_admin_active(uid)
    except PermissionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await repo.log_admin(callback.from_user.id, "admin.toggle", f"user_id={uid}, active={active}")
    await callback.answer("✅ Faollashtirildi" if active else "❌ O‘chirildi")
    await _render_admins(callback, repo)


@router.callback_query(F.data.startswith("adm:admrm:"))
async def admin_admin_remove_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    uid = _int_suffix(callback.data, 2)
    if uid is None:
        await callback.answer("Administrator topilmadi.", show_alert=True)
        return
    try:
        await repo.remove_admin(uid)
    except PermissionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await repo.log_admin(callback.from_user.id, "admin.remove", f"user_id={uid}")
    await callback.answer("🗑 Administrator o‘chirildi")
    await _render_admins(callback, repo)


@router.callback_query(F.data == "adm:admadd")
async def admin_admin_add_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    await state.set_state(AdminStates.waiting_input)
    await state.update_data(action="admin_add")
    await callback.answer()
    await safe_answer(
        callback.message,
        "➕ <b>Yangi admin qo‘shish</b>\n\n"
        "Foydalanuvchining <b>Telegram ID</b> raqamini yoki <b>@username</b> ini yuboring.\n"
        "Foydalanuvchi avval botdan foydalangan bo‘lishi kerak.\n\n"
        "Misol: <code>123456789</code> yoki <code>@ali_uz</code>",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data.startswith("adm:admrole:"))
async def admin_admin_role_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer("Noto‘g‘ri amal.", show_alert=True)
        return
    try:
        uid = int(parts[2])
    except ValueError:
        await callback.answer("Noto‘g‘ri foydalanuvchi.", show_alert=True)
        return
    role_code = parts[3]
    if role_code not in ASSIGNABLE_ROLE_CODES:
        await callback.answer("Bu rolni tayinlash mumkin emas.", show_alert=True)
        return
    data = await state.get_data()
    if data.get("action") == "admin_pick_role" and data.get("target_user_id") not in (None, uid):
        await callback.answer("Boshqa foydalanuvchi uchun rol tanlanmoqda. Qaytadan boshlang.", show_alert=True)
        return
    try:
        await repo.set_admin(uid, role_code, callback.from_user.id)
    except PermissionError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await state.clear()
    await repo.log_admin(callback.from_user.id, "admin.set_role", f"user_id={uid}, role={role_code}")
    await callback.answer(f"✅ Rol tayinlandi: {role_code}")
    await _render_admins(callback, repo)


@router.callback_query(F.data == "adm:roles")
async def admin_roles_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    await callback.answer()
    roles = await repo.list_roles()
    codes = [str(r["code"]) for r in roles]
    await _safe_edit_text(callback, _roles_text(roles), admin_roles_keyboard(codes))


@router.callback_query(F.data.startswith("adm:roleinfo:"))
async def admin_role_info_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_ADMINS):
        return
    code = (callback.data or "").split(":", 2)[2] if callback.data else ""
    role = await repo.get_role(code)
    if not role:
        await callback.answer("Rol topilmadi.", show_alert=True)
        return
    await callback.answer()
    perms = role.get("permissions") or []
    perm_lines = "\n".join(f"• {PERMISSION_LABELS.get(p, p)} (<code>{esc(p)}</code>)" for p in perms) if "*" not in perms else "• Barcha ruxsatlar (*)"
    lines = [
        f"🎭 <b>{esc(role.get('name_uz') or code)}</b>",
        f"Kod: <code>{esc(code)}</code>",
        "",
        "<b>Ruxsatlar:</b>",
        perm_lines,
    ]
    await _safe_edit_text(callback, "\n".join(lines), admin_roles_keyboard([str(r["code"]) for r in await repo.list_roles()]))


# ---------------------------------------------------------------------------
# Ma’lumotlar bazasi
# ---------------------------------------------------------------------------
async def _render_db(callback: CallbackQuery, db: Database) -> None:
    info = await db.database_info()
    counts = info.get("counts") or {}
    lines = [
        "💾 <b>MA’LUMOTLAR BAZASI</b>",
        "",
        f"📁 Fayl: <code>{esc(info.get('path') or '—')}</code>",
        f"📦 Hajmi: <b>{_fmt_size(info.get('size_bytes'))}</b>",
        f"🧩 Butunlik tekshiruvi: {'✅ OK' if info.get('integrity') else '❌ Xatolik'}",
        f"🗂 Zaxira nusxalari: <b>{info.get('backup_count', 0)}</b> ({_fmt_size(info.get('backup_size_bytes'))})",
        "",
        "<b>Jadval yozuvlari:</b>",
    ]
    keys = list(counts.keys())
    for i in range(0, len(keys), 2):
        pair = keys[i:i + 2]
        lines.append(" · ".join(f"{k}: {counts.get(k, 0)}" for k in pair))
    lines.extend(
        [
            "",
            "⚠️ Tiklash amali bazani tanlangan zaxira nusxa bilan almashtiradi. Ehtiyotkorlik bilan foydalaning.",
        ]
    )
    backups = db.list_backups()
    await _safe_edit_text(callback, "\n".join(lines), admin_db_keyboard(backups))


@router.callback_query(F.data == "adm:db")
async def admin_db_callback(callback: CallbackQuery, repo: Repository, db: Database) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    await callback.answer()
    await _render_db(callback, db)


@router.callback_query(F.data == "adm:backup")
async def admin_backup_callback(callback: CallbackQuery, repo: Repository, db: Database) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    try:
        path = await db.backup("manual")
    except Exception as exc:
        logger.warning("Zaxira nusxa yaratishda xato: %s", type(exc).__name__)
        await callback.answer("❌ Zaxira nusxa yaratib bo‘lmadi.", show_alert=True)
        return
    await repo.log_admin(callback.from_user.id, "db.backup", f"file={path.name}")
    await callback.answer(f"✅ Zaxira nusxa yaratildi: {path.name}")
    await _render_db(callback, db)


@router.callback_query(F.data.startswith("adm:deldb:"))
async def admin_db_delete_callback(callback: CallbackQuery, repo: Repository, db: Database) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    name = (callback.data or "")[len("adm:deldb:"):]
    try:
        await db.delete_backup(name)
        await repo.log_admin(callback.from_user.id, "db.delete_backup", f"file={name}")
    except (ValueError, FileNotFoundError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await callback.answer("🗑 Zaxira nusxa o‘chirildi")
    await _render_db(callback, db)


@router.callback_query(F.data.startswith("adm:restore:"))
async def admin_restore_confirm_request(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    parts = (callback.data or "").split(":", 2)
    if len(parts) < 3:
        await callback.answer("Noto‘g‘ri fayl nomi.", show_alert=True)
        return
    name = parts[2]
    await callback.answer()
    await _safe_edit_text(
        callback,
        f"♻️ <b>Zaxira nusxasidan tiklash</b>\n\n"
        f"Fayl: <code>{esc(name)}</code>\n\n"
        "⚠️ Joriy baza ma’lumotlari ushbu zaxira nusxa bilan almashtiriladi. "
        "Avval joriy holatdan zaxira nusxa olish tavsiya etiladi.\n\n"
        "Rostdan ham tiklaysizmi?",
        admin_restore_confirm_keyboard(name),
    )


@router.callback_query(F.data.startswith("adm:restoreyes:"))
async def admin_restore_confirm_callback(callback: CallbackQuery, repo: Repository, db: Database) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    parts = (callback.data or "").split(":", 2)
    if len(parts) < 3:
        await callback.answer("Noto‘g‘ri fayl nomi.", show_alert=True)
        return
    name = parts[2]
    try:
        await db.restore_backup(name)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        await callback.answer(f"❌ Tiklab bo‘lmadi: {str(exc)[:150]}", show_alert=True)
        return
    except Exception as exc:  # pragma: no cover - himoya
        logger.exception("Zaxira nusxasini tiklashda xato: %s", type(exc).__name__)
        await callback.answer("❌ Tiklashda kutilmagan xatolik.", show_alert=True)
        return
    await repo.log_admin(callback.from_user.id, "db.restore", f"file={name}")
    await callback.answer("✅ Baza zaxira nusxadan tiklandi")
    await _render_db(callback, db)


@router.callback_query(F.data == "adm:dbcheck")
async def admin_db_check_callback(callback: CallbackQuery, repo: Repository, db: Database) -> None:
    if not await _require_cb(callback, repo, PERM_DATABASE):
        return
    await callback.answer("🔍 Tekshirilmoqda...")
    ok = await db.integrity_check()
    await repo.log_admin(callback.from_user.id, "db.integrity_check", f"ok={ok}")
    await callback.answer("✅ Baza butun" if ok else "❌ Butunlikda muammo bor", show_alert=True)
    await _render_db(callback, db)


# ---------------------------------------------------------------------------
# Admin loglari
# ---------------------------------------------------------------------------
async def _render_logs(callback: CallbackQuery, repo: Repository, offset: int) -> None:
    offset = max(0, offset)
    total = await repo.count_admin_logs()
    logs = await repo.get_admin_logs(limit=LOGS_PAGE_SIZE, offset=offset)
    await _safe_edit_text(callback, _logs_text(logs, offset, total), _logs_keyboard(offset, total))


@router.callback_query(F.data == "adm:logs")
async def admin_logs_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_LOGS):
        return
    await callback.answer()
    await _render_logs(callback, repo, 0)


@router.callback_query(F.data.startswith("adm:logs:"))
async def admin_logs_page_callback(callback: CallbackQuery, repo: Repository) -> None:
    if not await _require_cb(callback, repo, PERM_LOGS):
        return
    await callback.answer()
    await _render_logs(callback, repo, _int_suffix(callback.data, 2) or 0)


# ---------------------------------------------------------------------------
# Tizim holati
# ---------------------------------------------------------------------------
@router.callback_query(F.data == "adm:sys")
async def admin_system_callback(callback: CallbackQuery, repo: Repository, db: Database, bot: Bot, settings: Settings, **data: Any) -> None:
    if not await _require_cb(callback, repo, PERM_SYSTEM):
        return
    await callback.answer()
    counts = await repo.get_system_counts()
    db_info = await db.database_info()
    started_at = data.get("started_at") or now_utc()
    scheduler_manager = data.get("scheduler_manager")
    text = _system_status_text(bot, db, scheduler_manager, started_at, counts, db_info, settings)
    await _safe_edit_text(callback, text, admin_back_keyboard())


# ---------------------------------------------------------------------------
# FSM: matnli kiritishlar
# ---------------------------------------------------------------------------
def _parse_channel_input(text: str) -> tuple[str, str, str | None, str | None]:
    """Kanal kiritmasini ajratadi va manzilni Bot API uchun chat_id ga normallashtiradi.

    Qabul qiladi:
    - bitta qiymat: havola (<code>https://t.me/username</code>, <code>t.me/c/...</code>),
      <code>@username</code> yoki <code>-100...</code> raqamli ID;
    - to‘liq format: <code>chat_id | nomi | @username | taklif havolasi</code>.
    """
    parts = [p.strip() for p in (text or "").split("|")]
    if len(parts) > 4:
        raise ValueError("Juda ko‘p maydon. Format: <code>chat_id | nomi | @username | havola</code>")
    if len(parts) == 1:
        chat_ref, title, username, invite = parts[0], "", None, None
    else:
        if not parts[0] or not parts[1]:
            raise ValueError(
                "Format noto‘g‘ri. <code>chat_id | nomi</code> ko‘rinishida yoki faqat kanal havolasini yuboring."
            )
        chat_ref, title = parts[0], parts[1]
        username = parts[2].lstrip("@").strip() or None if len(parts) > 2 else None
        invite = parts[3].strip() or None if len(parts) > 3 else None
    chat_id, parsed_username = normalize_channel_ref(chat_ref)
    if parsed_username and not username:
        username = parsed_username
    if invite and not invite.startswith(("http://", "https://", "tg://")):
        raise ValueError("Taklif havolasi http://, https:// yoki tg:// bilan boshlanishi kerak.")
    if len(chat_id) > 80 or len(title) > 120:
        raise ValueError("Chat ID yoki nomi juda uzun.")
    return chat_id, title[:120], (username[:64] if username else None), (invite[:300] if invite else None)


async def _resolve_channel(
    bot: Bot, chat_id: str, title: str, username: str | None, invite: str | None
) -> tuple[str, str, str | None, str | None]:
    """Kanalni Telegram orqali tekshiradi va ma’lumotlarini to‘ldiradi.

    Raqamli chat_id, haqiqiy nom, username va taklif havolasini qaytaradi.
    Bot kanalni ko‘ra olmasa yoki unda administrator bo‘lmasa ValueError ko‘taradi.
    """
    target: int | str = int(chat_id) if chat_id.lstrip("-").isdigit() else chat_id
    try:
        chat = await bot.get_chat(target)
    except TelegramRetryAfter:
        raise ValueError("Telegram juda ko‘p so‘rov qaytardi. Birozdan so‘ng qayta urinib ko‘ring.") from None
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        logger.warning("Kanal topilmadi (%s): %s", chat_id, exc)
        raise ValueError(
            "Kanal topilmadi. Havola yoki ID noto‘g‘ri, yoxud bot kanalga qo‘shilmagan bo‘lishi mumkin. "
            "Botni kanalga administrator qilib qo‘shib, qayta yuboring."
        ) from None
    except Exception as exc:
        logger.info("Kanal ma’lumotlarini Telegramdan olib bo‘lmadi: %s", type(exc).__name__)
        raise ValueError("Telegram bilan aloqada xatolik yuz berdi. Birozdan so‘ng qayta urinib ko‘ring.") from None

    chat_type = str(getattr(chat, "type", "") or "").lower()
    if chat_type and chat_type not in ("channel", "supergroup", "group"):
        raise ValueError("Bu manzil kanal yoki guruhga tegishli emas.")

    resolved_chat_id = str(getattr(chat, "id", "") or chat_id).strip()
    resolved_title = (str(getattr(chat, "title", "") or "") or title or "Kanal")[:120]
    resolved_username = username
    chat_username = str(getattr(chat, "username", "") or "").lstrip("@")
    if chat_username:
        resolved_username = chat_username[:64]

    bot_id = getattr(bot, "id", None)
    if bot_id is None:
        try:
            bot_id = (await bot.get_me()).id
        except Exception:
            bot_id = None
    if bot_id is not None:
        check_target: int | str = (
            int(resolved_chat_id) if resolved_chat_id.lstrip("-").isdigit() else resolved_chat_id
        )
        try:
            member = await bot.get_chat_member(check_target, int(bot_id))
            bot_status = str(getattr(member, "status", "") or "").lower()
        except Exception:
            bot_status = ""
        if bot_status not in ("administrator", "creator", "owner"):
            raise ValueError(
                "Bot bu kanalda administrator emas. Majburiy obunani tekshirish uchun botni kanalga "
                "administrator qilib qo‘shib, qayta yuboring."
            )

    resolved_invite = invite
    if not resolved_invite:
        chat_invite = str(getattr(chat, "invite_link", "") or "").strip()
        if chat_invite.startswith(("http://", "https://")):
            resolved_invite = chat_invite[:300]
    if not resolved_invite and resolved_username:
        resolved_invite = f"https://t.me/{resolved_username}"
    return resolved_chat_id, resolved_title, resolved_username, resolved_invite


async def _find_user_for_admin(repo: Repository, raw: str) -> int | None:
    text = raw.strip()
    if text.isdigit():
        return int(text)
    query = normalize_city_query(text.lstrip("@")) if text.startswith("@") else text.strip()
    if not query:
        return None
    found = await repo.find_users_by_name(query, limit=15)
    if text.startswith("@"):
        for user in found:
            if str(user.get("username") or "").lower() == query.lower():
                return int(user["user_id"])
        return None
    for user in found:
        if str(user.get("username") or "").lower() == query.lower():
            return int(user["user_id"])
    return int(found[0]["user_id"]) if len(found) == 1 else None


@router.message(AdminStates.waiting_input, F.photo)
async def admin_fsm_photo_handler(message: Message, state: Any, repo: Repository) -> None:
    data = await state.get_data()
    action = data.get("action")
    if action != "broadcast":
        await safe_answer(message, "Iltimos, matn kiriting yoki «❌ Bekor qilish» tugmasini bosing.")
        return
    photo = message.photo[-1]
    text, buttons = _parse_broadcast_content(message.caption or "")
    await state.update_data(
        action="broadcast", bcast_type="photo", bcast_file_id=photo.file_id, bcast_text=text, bcast_buttons=buttons
    )
    preview = text or "<i>(izohsiz rasm)</i>"
    btn_note = f"\n\n🔗 Tugmalar: {len(buttons)} ta" if buttons else ""
    await message.answer_photo(
        photo.file_id,
        caption=f"👀 <b>Ko‘rib chiqish:</b>\n\n{preview}{btn_note}\n\n<i>Tasdiqlaysizmi?</i>",
        parse_mode="HTML",
        reply_markup=admin_broadcast_confirm_keyboard(),
    )


@router.message(AdminStates.waiting_input, F.video)
async def admin_fsm_video_handler(message: Message, state: Any, repo: Repository) -> None:
    data = await state.get_data()
    action = data.get("action")
    if action != "broadcast":
        await safe_answer(message, "Iltimos, matn kiriting yoki «❌ Bekor qilish» tugmasini bosing.")
        return
    video = message.video
    text, buttons = _parse_broadcast_content(message.caption or "")
    await state.update_data(
        action="broadcast", bcast_type="video", bcast_file_id=video.file_id, bcast_text=text, bcast_buttons=buttons
    )
    preview = text or "<i>(izohsiz video)</i>"
    btn_note = f"\n\n🔗 Tugmalar: {len(buttons)} ta" if buttons else ""
    await message.answer_video(
        video.file_id,
        caption=f"👀 <b>Ko‘rib chiqish:</b>\n\n{preview}{btn_note}\n\n<i>Tasdiqlaysizmi?</i>",
        parse_mode="HTML",
        reply_markup=admin_broadcast_confirm_keyboard(),
    )


@router.message(AdminStates.waiting_input, F.text == BTN_CANCEL)
async def admin_fsm_cancel_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    await safe_answer(message, "❌ Amal bekor qilindi.", reply_markup=main_menu_keyboard(True))
    await safe_answer(message, "🛠 Kerakli bo‘limni tanlang:", reply_markup=admin_main_keyboard())


@router.message(AdminStates.waiting_input, F.text, ~F.text.in_(ALL_MENU_TEXTS), ~F.text.startswith("/"))
async def admin_fsm_text_handler(message: Message, state: Any, repo: Repository, bot: Bot, **data: Any) -> None:
    admin_id = message.from_user.id
    text = (message.text or "").strip()
    state_data = await state.get_data()
    action = state_data.get("action")
    scheduler_manager = data.get("scheduler_manager")

    # ---- Foydalanuvchi qidiruvi ------------------------------------------------
    if action == "user_search":
        if len(text) < 2:
            await safe_answer(message, "🔍 Kamida 2 ta belgi kiriting.")
            return
        found = await repo.find_users_by_name(text[:60], limit=8)
        await state.clear()
        if not found:
            await safe_answer(message, "❌ Foydalanuvchi topilmadi.", reply_markup=admin_back_keyboard("adm:users:0"))
            return
        lines = [f"🔍 <b>Qidiruv natijalari:</b> <code>{esc(text[:60])}</code>", f"Topildi: {len(found)} ta", ""]
        for user in found:
            uid = int(user["user_id"])
            name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p) or "Noma’lum"
            username = f" @{user['username']}" if user.get("username") else ""
            blocked = " 🚫" if int(user.get("is_blocked") or 0) else ""
            lines.append(f"• <code>{uid}</code> — {esc(name)}{esc(username)} · {esc(user.get('city_name') or 'shahar tanlanmagan')}{blocked}")
        await safe_answer(
            message,
            "\n".join(lines),
            reply_markup=admin_users_keyboard(found, 0, 0, len(found) or 8),
            disable_web_page_preview=True,
        )
        return

    # ---- Kanal qo‘shish --------------------------------------------------------
    if action == "channel_add":
        try:
            chat_id, title, username, invite = _parse_channel_input(text)
            chat_id, title, username, invite = await _resolve_channel(bot, chat_id, title, username, invite)
        except ValueError as exc:
            await safe_answer(message, f"❌ {exc}\n\nQaytadan yuboring yoki bekor qiling.")
            return
        try:
            await repo.add_required_channel(
                chat_id=chat_id,
                title=title,
                username=username,
                invite_link=invite,
                added_by=admin_id,
            )
        except ValueError as exc:
            await safe_answer(message, f"❌ {esc(str(exc))}\n\nBoshqa ma’lumot yuboring yoki bekor qiling.")
            return
        await repo.log_admin(admin_id, "channel.add", f"chat_id={chat_id}, title={title}")
        await state.clear()
        invite_line = f"\n🔗 Havola: {esc(invite)}" if invite else ""
        await safe_answer(
            message,
            f"✅ <b>Kanal qo‘shildi</b>\n\n🏷 {esc(title)}\n🆔 <code>{esc(chat_id)}</code>{invite_line}",
            reply_markup=admin_back_keyboard("adm:channels"),
            disable_web_page_preview=True,
        )
        return

    # ---- Foydalanuvchiga shaxsiy xabar -----------------------------------------
    if action == "user_direct_msg":
        target_uid = int(state_data.get("target_user_id") or 0)
        if not target_uid or not text:
            await state.clear()
            await safe_answer(message, "⚠️ Qabul qiluvchi yoki matn topilmadi.", reply_markup=admin_back_keyboard("adm:users:0"))
            return
        try:
            await bot.send_message(
                chat_id=target_uid,
                text=f"📩 <b>Administrator xabari</b>\n\n{esc(text)}",
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            await repo.log_admin(admin_id, "user.message", f"user_id={target_uid}")
            await state.clear()
            await safe_answer(
                message,
                f"✅ Shaxsiy xabar <code>{target_uid}</code> foydalanuvchisiga yuborildi.",
                reply_markup=admin_back_keyboard(f"adm:user:{target_uid}"),
            )
        except TelegramForbiddenError:
            await repo.set_user_blocked(target_uid, True)
            await state.clear()
            await safe_answer(
                message,
                f"❌ Foydalanuvchi (<code>{target_uid}</code>) botni bloklagan.",
                reply_markup=admin_back_keyboard(f"adm:user:{target_uid}"),
            )
        except Exception as exc:
            await state.clear()
            await safe_answer(
                message,
                f"❌ Xabar yuborib bo‘lmadi: {esc(type(exc).__name__)}",
                reply_markup=admin_back_keyboard(f"adm:user:{target_uid}"),
            )
        return

    # ---- Kanalni tahrirlash ----------------------------------------------------
    if action == "channel_edit":
        cid = int(state_data.get("channel_id") or 0)
        if not cid:
            await state.clear()
            await safe_answer(message, "❌ Kanal topilmadi.", reply_markup=admin_back_keyboard("adm:channels"))
            return
        try:
            chat_id, title, username, invite = _parse_channel_input(text)
            chat_id, title, username, invite = await _resolve_channel(bot, chat_id, title, username, invite)
        except ValueError as exc:
            await safe_answer(message, f"❌ {exc}\n\nQaytadan yuboring yoki bekor qiling.")
            return
        try:
            await repo.update_required_channel(
                cid,
                chat_id=chat_id,
                title=title,
                username=username,
                invite_link=invite,
            )
        except ValueError as exc:
            await safe_answer(message, f"❌ {esc(str(exc))}\n\nBoshqa ma’lumot yuboring yoki bekor qiling.")
            return
        await repo.log_admin(admin_id, "channel.edit", f"channel_id={cid}, chat_id={chat_id}")
        await state.clear()
        await safe_answer(
            message,
            f"✅ <b>Kanal #{cid} yangilandi</b>\n\n🏷 {esc(title)}\n🆔 <code>{esc(chat_id)}</code>",
            reply_markup=admin_back_keyboard("adm:channels"),
            disable_web_page_preview=True,
        )
        return

    # ---- Ommaviy xabar matni ---------------------------------------------------
    if action == "broadcast":
        clean_text, buttons = _parse_broadcast_content(text)
        if not clean_text and not buttons:
            await safe_answer(message, "⚠️ Bo‘sh xabar yuborib bo‘lmaydi.")
            return
        await state.update_data(
            action="broadcast", bcast_type="text", bcast_file_id=None, bcast_text=clean_text, bcast_buttons=buttons
        )
        btn_note = f"\n\n🔗 Tugmalar: {len(buttons)} ta" if buttons else ""
        await message.answer(
            f"👀 <b>Ko‘rib chiqish:</b>\n\n{clean_text}{btn_note}\n\n<i>Tasdiqlaysizmi?</i>",
            parse_mode="HTML",
            reply_markup=admin_broadcast_confirm_keyboard(),
            disable_web_page_preview=True,
        )
        return

    # ---- Bot sozlamasini o‘zgartirish -----------------------------------------
    if action == "setting":
        key = str(state_data.get("key") or "")
        spec = SETTING_BY_KEY.get(key)
        if spec is None:
            await state.clear()
            await safe_answer(message, "❌ Sozlama topilmadi.", reply_markup=admin_back_keyboard())
            return
        try:
            value = validate_setting_value(spec, text)
        except ValueError as exc:
            await safe_answer(message, f"❌ {esc(str(exc))}\n\nQaytadan kiriting yoki bekor qiling.")
            return
        await repo.set_bot_setting(key, value, admin_id)
        await repo.log_admin(admin_id, "setting.update", f"{key}={value}")
        rescheduled = False
        if scheduler_manager is not None and key == "monitor_interval_minutes":
            try:
                rescheduled = bool(scheduler_manager.reschedule_monitor(int(value)))
            except Exception:  # pragma: no cover - himoya
                rescheduled = False
        await state.clear()
        back_section = spec.section if spec.section in SECTION_PERMISSIONS else "all"
        await safe_answer(
            message,
            f"✅ <b>{esc(spec.label)}</b> yangilandi.\n\nYangi qiymat: <code>{esc(str(value))}</code>"
            + ("\n⏰ Monitoring jadvali qayta sozlandi." if rescheduled else ""),
            reply_markup=admin_back_keyboard(f"adm:sec:{back_section}"),
        )
        return

    # ---- RSS manbani tahrirlash ------------------------------------------------
    if action == "news_edit":
        sid = int(state_data.get("source_id") or 0)
        parts = [p.strip() for p in text.split("|")]
        if not sid or len(parts) not in (3, 4) or not parts[0] or not parts[1]:
            await safe_answer(
                message,
                "❌ Format: <code>nomi | rss_url | turkum | til</code>\n\nQaytadan yuboring yoki bekor qiling.",
            )
            return
        name, url, category = parts[0], parts[1], parts[2].lower()
        language = parts[3].lower() if len(parts) == 4 and parts[3] else "en"
        if not url.startswith(("http://", "https://")):
            await safe_answer(message, "❌ RSS URL <code>http://</code> yoki <code>https://</code> bilan boshlanishi kerak.")
            return
        if category not in NEWS_CATEGORIES:
            await safe_answer(
                message,
                f"❌ Noma’lum turkum. Ruxsat etilganlar: <code>{esc(', '.join(NEWS_CATEGORIES.keys()))}</code>",
            )
            return
        if language not in ("uz", "en", "ru"):
            await safe_answer(message, "❌ Til <code>uz</code>, <code>en</code> yoki <code>ru</code> bo‘lishi kerak.")
            return
        await repo.update_news_source(sid, name=name[:100], url=url[:800], category=category, language=language)
        await repo.log_admin(admin_id, "news_source.edit", f"source_id={sid}, name={name[:80]}, category={category}")
        await state.clear()
        await safe_answer(
            message,
            f"✅ <b>RSS manba #{sid} yangilandi</b>\n\n🏷 {esc(name[:100])}\n🗂 {esc(NEWS_CATEGORIES.get(category, category))}",
            reply_markup=admin_back_keyboard("adm:news"),
        )
        return

    # ---- RSS manba qo‘shish ----------------------------------------------------
    if action == "news_add":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) not in (3, 4) or not parts[0] or not parts[1]:
            await safe_answer(
                message,
                "❌ Format: <code>nomi | rss_url | turkum | til</code>\n\nQaytadan yuboring yoki bekor qiling.",
            )
            return
        name, url, category = parts[0], parts[1], parts[2].lower()
        language = parts[3].lower() if len(parts) == 4 and parts[3] else "en"
        if not url.startswith(("http://", "https://")):
            await safe_answer(message, "❌ RSS URL <code>http://</code> yoki <code>https://</code> bilan boshlanishi kerak.")
            return
        if category not in NEWS_CATEGORIES:
            await safe_answer(
                message,
                f"❌ Noma’lum turkum. Ruxsat etilganlar: <code>{esc(', '.join(NEWS_CATEGORIES.keys()))}</code>",
            )
            return
        if language not in ("uz", "en", "ru"):
            await safe_answer(message, "❌ Til <code>uz</code>, <code>en</code> yoki <code>ru</code> bo‘lishi kerak.")
            return
        try:
            source_id = await repo.add_news_source(name[:100], url[:800], category, language)
        except ValueError as exc:
            await safe_answer(message, f"❌ {esc(str(exc))}")
            return
        await repo.log_admin(admin_id, "news_source.add", f"source_id={source_id}, name={name[:80]}, category={category}")
        await state.clear()
        await safe_answer(
            message,
            f"✅ <b>RSS manba qo‘shildi</b>\n\n🏷 {esc(name[:100])}\n🗂 {esc(NEWS_CATEGORIES.get(category, category))}\n🌐 <code>{esc(url[:300])}</code>",
            reply_markup=admin_back_keyboard("adm:news"),
        )
        return

    # ---- AI maydonini tahrirlash ----------------------------------------------
    if action == "ai_field":
        field = str(state_data.get("field") or "")
        if field not in AI_TEXT_FIELDS:
            await state.clear()
            await safe_answer(message, "❌ Maydon topilmadi.", reply_markup=admin_back_keyboard("adm:ai"))
            return
        if len(text) > 4000:
            await safe_answer(message, "❌ Matn juda uzun (maksimum 4000 belgi).")
            return
        try:
            await repo.update_ai_settings(updated_by=admin_id, **{field: text})
        except (ValueError, TypeError) as exc:
            await safe_answer(message, f"❌ {esc(str(exc))}\n\nQaytadan kiriting yoki bekor qiling.")
            return
        await repo.log_admin(admin_id, "ai.update", f"field={field}")
        await state.clear()
        display = truncate(text, 300)
        await safe_answer(
            message,
            f"✅ <b>{esc(AI_FIELD_LABELS.get(field, field))}</b> yangilandi.\n\nYangi qiymat: <code>{esc(display)}</code>",
            reply_markup=admin_back_keyboard("adm:ai"),
        )
        return

    # ---- Admin qo‘shish --------------------------------------------------------
    if action == "admin_add":
        uid = await _find_user_for_admin(repo, text)
        if uid is None:
            await safe_answer(
                message,
                "❌ Foydalanuvchi topilmadi. Avval botdan foydalangan foydalanuvchining ID raqamini yuboring.",
            )
            return
        user = await repo.get_user(uid)
        if not user:
            await safe_answer(message, "❌ Bunday foydalanuvchi bazada yo‘q. Avval u botga /start yozishi kerak.")
            return
        await state.update_data(action="admin_pick_role", target_user_id=uid)
        await safe_answer(
            message,
            f"👤 Foydalanuvchi: <b>{esc(user.get('first_name') or '—')}</b> (<code>{uid}</code>)\n\n"
            "Endi rolini tanlang:",
            reply_markup=admin_roles_keyboard(list(ASSIGNABLE_ROLE_CODES), user_id=uid),
        )
        return

    if action == "admin_pick_role":
        await safe_answer(message, "🎭 Iltimos, rolni quyidagi tugmalardan tanlang yoki bekor qiling.")
        return

    # Noma’lum holat
    await state.clear()
    await safe_answer(message, "ℹ️ Holat eskirgan. Admin panelni qaytadan oching.", reply_markup=admin_main_keyboard())
