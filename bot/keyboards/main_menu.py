"""Asosiy reply klaviaturalar."""
from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from utils.constants import (
    BTN_ABOUT,
    BTN_ADMIN,
    BTN_AI,
    BTN_AIR,
    BTN_ALERTS,
    BTN_BACK,
    BTN_CANCEL,
    BTN_CITY,
    BTN_DAYS14,
    BTN_NEWS,
    BTN_RAIN,
    BTN_SETTINGS,
    BTN_SNOW,
    BTN_SUN,
    BTN_TODAY,
    BTN_WEATHER_NOW,
    BTN_WEEKLY,
)


def main_menu_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows: list[list[str]] = [
        [BTN_WEATHER_NOW, BTN_TODAY],
        [BTN_WEEKLY, BTN_DAYS14],
        [BTN_RAIN, BTN_SNOW],
        [BTN_ALERTS, BTN_AIR],
        [BTN_SUN, BTN_NEWS],
        [BTN_AI, BTN_CITY],
        [BTN_SETTINGS, BTN_ABOUT],
    ]
    if is_admin:
        rows.append([BTN_ADMIN])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=text) for text in row] for row in rows],
        resize_keyboard=True,
        input_field_placeholder="Bo‘limni tanlang yoki shahar nomini yozing",
    )


def location_request_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📍 Joylashuvni yuborish", request_location=True)],
            [KeyboardButton(text=BTN_BACK)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Shahar nomini yozing yoki joylashuvni yuboring",
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        input_field_placeholder="Qiymatni kiriting yoki bekor qiling",
    )
