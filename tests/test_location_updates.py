"""Joylashuv yangilanishi va jonli joylashuvlarni test qilish."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from bot.handlers.city import _handle_location
from bot.states import CityStates


class FakeLocationGeo:
    def __init__(self, place):
        self.place = place

    async def reverse(self, latitude, longitude):
        return self.place


class FakeMessage:
    def __init__(self, latitude, longitude):
        self.location = SimpleNamespace(latitude=latitude, longitude=longitude)
        self.from_user = SimpleNamespace(id=222)
        self.answer_calls=[]
    async def answer(self, *args, **kwargs):
        self.answer_calls.append((args, kwargs))


class FakeState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def clear(self):
        self.state = None


async def test_location_replaces_previous_city(repo):
    await repo.ensure_user(222, first_name="Test")
    await repo.set_user_location(222, "Toshkent", 41.31, 69.24, "O‘zbekiston", "Toshkent", "Asia/Tashkent")

    await repo.set_user_location(222, "Samarqand", 39.6542, 66.9597, "O‘zbekiston", "Samarqand", "Asia/Tashkent")

    location = await repo.get_user_location(222)
    assert location["city_name"] == "Samarqand"
    assert float(location["latitude"]) == 39.6542
    assert float(location["longitude"]) == 66.9597


async def test_location_message_auto_updates(repo):
    await repo.ensure_user(222, first_name="Test")
    await repo.set_user_location(222, "Toshkent", 41.31, 69.24, "O‘zbekiston", "Toshkent", "Asia/Tashkent")

    message = FakeMessage(39.6542, 66.9597)
    state = FakeState()
    geo = FakeLocationGeo({"name": "Samarqand", "country": "O‘zbekiston", "admin1": "Samarqand", "timezone": "Asia/Tashkent"})

    await _handle_location(message, state, repo, geo)

    location = await repo.get_user_location(222)
    assert location["city_name"] == "Samarqand"
    assert location["latitude"] == 39.6542
    assert location["longitude"] == 66.9597
