"""FSM holatlari."""
from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class CityStates(StatesGroup):
    waiting_city = State()


class AIChatStates(StatesGroup):
    active = State()


class SettingsStates(StatesGroup):
    waiting_time = State()


class AdminStates(StatesGroup):
    waiting_input = State()
