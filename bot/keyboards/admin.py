"""Administrator paneli uchun inline klaviaturalar."""
from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils.constants import SECTION_TITLES, SettingSpec


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _nav_row(back_data: str = "adm:home") -> list[InlineKeyboardButton]:
    return [_btn("⬅️ Orqaga", back_data), _btn("🏠 Asosiy menyu", "ui:home")]


def admin_main_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [_btn("📊 Statistika", "adm:stats"), _btn("👥 Foydalanuvchilar", "adm:users:0")],
        [_btn("📢 Majburiy obuna", "adm:channels"), _btn("📨 Ommaviy xabar", "adm:bcast")],
        [_btn("🌦 Ob-havo boshqaruvi", "adm:sec:weather"), _btn("🌧 Yomg‘ir boshqaruvi", "adm:sec:rain")],
        [_btn("❄️ Qor boshqaruvi", "adm:sec:snow"), _btn("⚠️ Ogohlantirishlar", "adm:sec:alerts")],
        [_btn("📰 Yangiliklar", "adm:news"), _btn("🤖 AI boshqaruvi", "adm:ai")],
        [_btn("🔌 API holati", "adm:api"), _btn("🧑‍💼 Adminlar va rollar", "adm:admins")],
        [_btn("💾 Ma’lumotlar bazasi", "adm:db"), _btn("📜 Admin loglari", "adm:logs")],
        [_btn("🖥 Tizim holati", "adm:sys"), _btn("🧩 Barcha sozlamalar", "adm:sec:all")],
        [_btn("🏠 Asosiy menyu", "ui:home")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_back_keyboard(back_data: str = "adm:home") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[_nav_row(back_data)])


def admin_settings_keyboard(section_title: str, specs: list[SettingSpec], raw: dict[str, Any], back_data: str = "adm:home") -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx, spec in enumerate(specs):
        value = raw.get(spec.key, spec.default)
        if spec.kind == "bool":
            display = "✅" if str(value) in {"1", "True", "true"} else "❌"
        else:
            display = str(value)
            if len(display) > 18:
                display = display[:17] + "…"
        rows.append([_btn(f"{spec.label}: {display}", f"adm:set:{spec.key}")])
    rows.append(_nav_row(back_data))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_users_keyboard(users: list[dict[str, Any]], offset: int, total: int, limit: int = 8) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for user in users:
        uid = int(user["user_id"])
        block_mark = "🚫" if int(user.get("is_blocked") or 0) else "👤"
        name = (user.get("first_name") or "Noma’lum")[:20]
        rows.append([_btn(f"{block_mark} {name} ({uid})", f"adm:user:{uid}")])
    nav: list[InlineKeyboardButton] = []
    if offset > 0:
        nav.append(_btn("⬅️ Oldingi", f"adm:users:{max(0, offset - limit)}"))
    if offset + limit < total:
        nav.append(_btn("Keyingi ➡️", f"adm:users:{offset + limit}"))
    if nav:
        rows.append(nav)
    rows.append([_btn("🔍 Foydalanuvchini qidirish", "adm:usearch")])
    rows.append(_nav_row("adm:home"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_user_detail_keyboard(user_id: int, is_blocked: bool, is_admin: bool) -> InlineKeyboardMarkup:
    rows = [
        [_btn("✅ Blokdan chiqarish" if is_blocked else "🚫 Bloklash", f"adm:ublock:{user_id}")],
        [_btn("✉️ Shaxsiy xabar yuborish", f"adm:umsg:{user_id}")],
    ]
    if is_admin:
        rows.append([_btn("🧑‍💼 Adminlar bo‘limi", "adm:admins")])
    rows.append(_nav_row("adm:users:0"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_channel_detail_keyboard(channel_id: int) -> InlineKeyboardMarkup:
    rows = [
        [_btn("✏️ Tahrirlash", f"adm:chedit:{channel_id}"), _btn("🔁 Yoqish/o‘chirish", f"adm:chtog:{channel_id}")],
        [_btn("🗑 O‘chirish", f"adm:chdel:{channel_id}")],
        _nav_row("adm:channels"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_channels_keyboard(channels: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for channel in channels:
        cid = int(channel["id"])
        mark = "✅" if int(channel.get("enabled") or 0) else "❌"
        title = str(channel.get("title") or channel.get("chat_id") or "Kanal")[:25]
        rows.append([_btn(f"{mark} {title}", f"adm:chinfo:{cid}"), _btn("🔁", f"adm:chtog:{cid}"), _btn("🗑", f"adm:chdel:{cid}")])
    rows.append([_btn("➕ Kanal qo‘shish", "adm:chadd")])
    rows.append(_nav_row("adm:home"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_news_keyboard(sources: list[dict[str, Any]], news_enabled: bool = True) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [_btn(f"📰 Bo‘lim holati: {'✅ Yoqilgan' if news_enabled else '❌ O‘chirilgan'}", "adm:newstog")],
    ]
    for src in sources:
        sid = int(src["id"])
        mark = "✅" if int(src.get("enabled") or 0) else "❌"
        name = str(src.get("name") or "Manba")[:25]
        rows.append([
            _btn(f"{mark} {name}", f"adm:ninfo:{sid}"),
            _btn("🔁", f"adm:ntog:{sid}"),
            _btn("🗑", f"adm:ndel:{sid}"),
        ])
    rows.append([_btn("➕ Manba qo‘shish", "adm:nadd"), _btn("🔄 Hozir yangilash", "adm:nfetch")])
    rows.append([_btn("📤 So‘nggi yangilikni yuborish", "adm:nsend")])
    rows.append(_nav_row("adm:home"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_news_detail_keyboard(source_id: int) -> InlineKeyboardMarkup:
    rows = [
        [_btn("✏️ Tahrirlash", f"adm:nedit:{source_id}"), _btn("🔁 Yoqish/o‘chirish", f"adm:ntog:{source_id}")],
        [_btn("🗑 O‘chirish", f"adm:ndel:{source_id}")],
        _nav_row("adm:news"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_ai_keyboard(ai_settings: dict[str, Any], key_present: bool) -> InlineKeyboardMarkup:
    rows = [
        [_btn(f"🔌 Holat: {'✅ Yoqilgan' if int(ai_settings.get('enabled') or 0) else '❌ O‘chirilgan'}", "adm:aiedit:enabled")],
        [_btn(f"🧠 Model: {ai_settings.get('model') or '—'}", "adm:aiedit:model")],
        [_btn(f"🌐 Base URL: {str(ai_settings.get('base_url') or '—')[:30]}", "adm:aiedit:base_url")],
        [_btn(f"🏷 Provayder: {ai_settings.get('provider') or '—'}", "adm:aiedit:provider")],
        [_btn(f"📊 Kunlik limit: {ai_settings.get('max_requests_per_day')}", "adm:aiedit:max_requests_per_day")],
        [_btn(f"🌡 Temperature: {ai_settings.get('temperature')}", "adm:aiedit:temperature")],
        [_btn("📝 Tizim ko‘rsatmasini tahrirlash", "adm:aiedit:system_prompt")],
        [_btn(f"🔑 API kaliti: {'✅ .env da mavjud' if key_present else '❌ .env da yo‘q (ichki rejim)'}", "adm:ai")],
        _nav_row("adm:home"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_ai_edit_keyboard(field: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if field == "enabled":
        rows.append([_btn("✅ Yoqish", "adm:aiset:enabled:1"), _btn("❌ O‘chirish", "adm:aiset:enabled:0")])
    rows.append([_btn("❌ Bekor qilish", "adm:ai")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_admins_keyboard(admins: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for admin in admins:
        uid = int(admin["user_id"])
        mark = "✅" if int(admin.get("is_active") or 0) else "❌"
        role_name = str(admin.get("role_name") or admin.get("role_code") or "")
        name = str(admin.get("first_name") or admin.get("username") or uid)[:18]
        rows.append([
            _btn(f"{mark} {name} — {role_name}", f"adm:adinfo:{uid}"),
            _btn("🔁", f"adm:admtog:{uid}"),
            _btn("🗑", f"adm:admrm:{uid}"),
        ])
    rows.append([_btn("➕ Admin qo‘shish", "adm:admadd"), _btn("📋 Rollar", "adm:roles")])
    rows.append(_nav_row("adm:home"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_roles_keyboard(role_codes: list[str], user_id: int | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code in role_codes:
        if user_id is None:
            rows.append([_btn(code, f"adm:roleinfo:{code}")])
        else:
            rows.append([_btn(code, f"adm:admrole:{user_id}:{code}")])
    if user_id is not None:
        rows.append([_btn("❌ Bekor qilish", "adm:admins")])
    else:
        rows.append(_nav_row("adm:admins"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_db_keyboard(backups: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [[_btn("💾 Zaxira nusxa yaratish", "adm:backup")]]
    for backup in backups[:8]:
        name = str(backup.get("name") or "")
        size_kb = int(backup.get("size") or backup.get("size_bytes") or 0) // 1024
        rows.append([
            _btn(f"♻️ Tiklash: {name} ({size_kb} KB)", f"adm:restore:{name}"),
            _btn("🗑", f"adm:deldb:{name}"),
        ])
    rows.append([_btn("🔍 Butunlikni tekshirish", "adm:dbcheck")])
    rows.append(_nav_row("adm:home"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_restore_confirm_keyboard(name: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("✅ Ha, tiklash", f"adm:restoreyes:{name}"), _btn("❌ Bekor qilish", "adm:db")],
        ]
    )


def admin_broadcast_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("✅ Yuborish", "adm:bcastconfirm"), _btn("❌ Bekor qilish", "adm:cancel")],
        ]
    )


def admin_edit_back_keyboard(back_data: str = "adm:home") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_btn("❌ Bekor qilish", "adm:cancel"), _btn("⬅️ Orqaga", back_data)]])
