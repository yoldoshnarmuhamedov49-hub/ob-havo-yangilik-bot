"""Foydalanuvchi sozlamalari handlerlari."""
from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import prompt_city_selection, safe_answer, safe_edit, settings_summary_text
from bot.keyboards.inline import settings_inline
from bot.keyboards.main_menu import cancel_keyboard, main_menu_keyboard
from bot.states import SettingsStates
from database.repository import Repository
from utils.constants import ALL_MENU_TEXTS, BTN_CANCEL, BTN_SETTINGS, USER_BOOL_SETTINGS, USER_TOGGLE_LABELS
from utils.helpers import esc, validate_time_str

logger = logging.getLogger(__name__)
router = Router(name="settings")


async def _render_settings(callback: CallbackQuery, repo: Repository, user_id: int) -> None:
    settings = await repo.get_user_settings(user_id)
    location = await repo.get_user_location(user_id)
    await safe_edit(callback, settings_summary_text(settings, location), settings_inline(settings))


@router.message(F.text == BTN_SETTINGS)
async def settings_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    user_id = message.from_user.id
    settings = await repo.get_user_settings(user_id)
    location = await repo.get_user_location(user_id)
    await safe_answer(
        message,
        settings_summary_text(settings, location),
        reply_markup=settings_inline(settings),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data.startswith("set:toggle:"))
async def settings_toggle_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    key = (callback.data or "").split(":", 2)[2] if callback.data else ""
    if key not in USER_BOOL_SETTINGS:
        await callback.answer("Bu sozlamani almashtirib bo‘lmaydi.", show_alert=True)
        return
    await state.clear()
    user_id = callback.from_user.id
    try:
        new_value = await repo.toggle_user_setting(user_id, key)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    label = USER_TOGGLE_LABELS.get(key, key)
    await callback.answer(("✅ Yoqildi: " if new_value else "❌ O‘chirildi: ") + label)
    await _render_settings(callback, repo, user_id)


@router.callback_query(F.data.startswith("set:units:"))
async def settings_units_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    value = (callback.data or "").split(":", 2)[2] if callback.data else ""
    if value not in ("metric", "imperial"):
        await callback.answer("Noto‘g‘ri birlik.", show_alert=True)
        return
    await state.clear()
    user_id = callback.from_user.id
    await repo.update_user_settings(user_id, units=value)
    await callback.answer("✅ Birliklar o‘zgartirildi: Metrik" if value == "metric" else "✅ Birliklar o‘zgartirildi: Imperial")
    await _render_settings(callback, repo, user_id)


@router.callback_query(F.data == "set:city")
async def settings_city_callback(callback: CallbackQuery, state: Any) -> None:
    await callback.answer()
    await prompt_city_selection(callback.message, state)


@router.callback_query(F.data.startswith("set:time:"))
async def settings_time_callback(callback: CallbackQuery, state: Any) -> None:
    kind = (callback.data or "").split(":", 2)[2] if callback.data else ""
    if kind not in ("daily", "evening"):
        await callback.answer("Noto‘g‘ri hisobot turi.", show_alert=True)
        return
    await state.set_state(SettingsStates.waiting_time)
    await state.update_data(kind=kind)
    await callback.answer()
    title = "Kunlik hisobot" if kind == "daily" else "Kechki hisobot"
    await safe_answer(
        callback.message,
        f"🕒 <b>{title} vaqti</b>\n\nVaqtni <code>HH:MM</code> formatida kiriting (masalan: <code>07:30</code> yoki <code>20:00</code>).\n"
        "Bekor qilish uchun «❌ Bekor qilish» tugmasini bosing.",
        reply_markup=cancel_keyboard(),
    )


@router.message(SettingsStates.waiting_time, F.text == BTN_CANCEL)
async def settings_time_cancel(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    is_admin = await repo.is_admin(message.from_user.id)
    await safe_answer(message, "❌ Vaqtni o‘zgartirish bekor qilindi.", reply_markup=main_menu_keyboard(is_admin))


@router.message(SettingsStates.waiting_time, F.text, ~F.text.in_(ALL_MENU_TEXTS))
async def settings_time_input(message: Message, state: Any, repo: Repository) -> None:
    data = await state.get_data()
    kind = data.get("kind") or "daily"
    try:
        value = validate_time_str(message.text or "")
    except ValueError as exc:
        await safe_answer(
            message,
            f"❌ {esc(str(exc))}\nIltimos, vaqtni <code>HH:MM</code> ko‘rinishida qayta kiriting (masalan, <code>07:30</code>).",
        )
        return
    field = "daily_time" if kind == "daily" else "evening_time"
    user_id = message.from_user.id
    await repo.ensure_user_settings(user_id)
    await repo.update_user_settings(user_id, **{field: value})
    await state.clear()
    title = "Kunlik hisobot vaqti" if kind == "daily" else "Kechki hisobot vaqti"
    is_admin = await repo.is_admin(user_id)
    await safe_answer(
        message,
        f"✅ {title} <b>{value}</b> ga o‘zgartirildi.\n"
        "Hisobot har kuni shu mahalliy vaqtda yuboriladi (agar u yoqilgan bo‘lsa).",
        reply_markup=main_menu_keyboard(is_admin),
    )
