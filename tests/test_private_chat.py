"""PrivateChatMiddleware testlari: bot faqat shaxsiy chatda ishlaydi."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from aiogram.types import CallbackQuery, Chat, Message, User

from bot.middlewares.private_chat import PrivateChatMiddleware

USER_ID = 222


def make_message(chat_id: int, chat_type: str, text: str = "salom") -> Message:
    return Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=chat_id, type=chat_type),
        from_user=User(id=USER_ID, is_bot=False, first_name="Test"),
        text=text,
    )


def make_callback(chat_id: int, chat_type: str, *, with_message: bool = True) -> CallbackQuery:
    kwargs = {}
    if with_message:
        kwargs["message"] = make_message(chat_id, chat_type, "eski xabar")
    return CallbackQuery(
        id="cb-1",
        from_user=User(id=USER_ID, is_bot=False, first_name="Test"),
        chat_instance="ci-1",
        data="weather:now",
        **kwargs,
    )


async def run_mw(mw: PrivateChatMiddleware, event):
    calls = []

    async def handler(ev, data):
        calls.append(ev)
        return "handled"

    result = await mw(handler, event, {})
    return result, calls


@pytest.mark.parametrize("chat_type", ["group", "supergroup", "channel"])
async def test_ignores_messages_from_groups_and_channels(chat_type):
    mw = PrivateChatMiddleware()
    result, calls = await run_mw(mw, make_message(-100123, chat_type, "🌤 Hozirgi ob-havo"))
    assert result is None and calls == []


async def test_allows_private_message():
    mw = PrivateChatMiddleware()
    result, calls = await run_mw(mw, make_message(USER_ID, "private", "/start"))
    assert result == "handled" and len(calls) == 1


@pytest.mark.parametrize("chat_type", ["group", "supergroup", "channel"])
async def test_ignores_callbacks_from_groups_and_channels(chat_type):
    mw = PrivateChatMiddleware()
    result, calls = await run_mw(mw, make_callback(-100123, chat_type))
    assert result is None and calls == []


async def test_allows_private_callback():
    mw = PrivateChatMiddleware()
    result, calls = await run_mw(mw, make_callback(USER_ID, "private"))
    assert result == "handled" and len(calls) == 1


async def test_ignores_callback_without_message():
    mw = PrivateChatMiddleware()
    result, calls = await run_mw(mw, make_callback(USER_ID, "private", with_message=False))
    assert result is None and calls == []


async def test_ignores_edited_messages_from_groups():
    mw = PrivateChatMiddleware()
    message = make_message(-100123, "supergroup")
    # edited_message ham Message obyekti bo‘lib, chat turi guruh bo‘lsa o‘tkazilmaydi.
    result, calls = await run_mw(mw, message)
    assert result is None and calls == []
