"""Majburiy obuna kanalini qo‘shish/tahrirlashda kiritishni tekshirish testlari."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.types import Chat, Message, User

from bot.handlers.admin import _parse_channel_input, _resolve_channel, admin_fsm_text_handler
from tests.conftest import OWNER_ID, FakeBot
from utils.helpers import normalize_channel_ref

CHANNEL_ID = -1001234567890


def make_admin_message(text: str) -> Message:
    return Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=OWNER_ID, type="private"),
        from_user=User(id=OWNER_ID, is_bot=False, first_name="Admin"),
        text=text,
    )


class FakeState:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = dict(data)
        self.cleared = False

    async def get_data(self) -> dict[str, Any]:
        return dict(self.data)

    async def update_data(self, **kwargs: Any) -> None:
        self.data.update(kwargs)

    async def clear(self) -> None:
        self.data.clear()
        self.cleared = True


def make_channel_chat(
    chat_id: int = CHANNEL_ID,
    *,
    title: str = "Meteora News",
    username: str | None = "meteora_news",
    chat_type: str = "channel",
    invite_link: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=chat_id, title=title, username=username, type=chat_type, invite_link=invite_link
    )


def setup_admin_bot(monkeypatch, *, status: str = "administrator") -> tuple[FakeBot, list[dict[str, Any]]]:
    bot = FakeBot()
    answers: list[dict[str, Any]] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(Message, "answer", fake_answer)
    bot.member_status[(CHANNEL_ID, bot.id)] = status
    return bot, answers


# ===========================================================================
# normalize_channel_ref / _parse_channel_input
# ===========================================================================
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://t.me/meteora_news", ("@meteora_news", "meteora_news")),
        ("http://t.me/meteora_news/", ("@meteora_news", "meteora_news")),
        ("t.me/meteora_news", ("@meteora_news", "meteora_news")),
        ("https://t.me/s/meteora_news", ("@meteora_news", "meteora_news")),
        ("https://t.me/meteora_news/45", ("@meteora_news", "meteora_news")),
        ("https://telegram.me/meteora_news", ("@meteora_news", "meteora_news")),
        ("tg://resolve?domain=meteora_news", ("@meteora_news", "meteora_news")),
        ("@meteora_news", ("@meteora_news", "meteora_news")),
        ("meteora_news", ("@meteora_news", "meteora_news")),
        ("-1001234567890", ("-1001234567890", None)),
        ("https://t.me/c/1234567890/45", ("-1001234567890", None)),
    ],
)
def test_normalize_channel_ref_accepts_links_usernames_and_ids(raw, expected):
    assert normalize_channel_ref(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "salom dunyo",
        "https://example.com/meteora_news",
        "https://t.me/",
        "https://t.me/+AbCdEfGh",
        "https://t.me/joinchat/AbCdEfGh",
        "https://t.me/share/url?url=https://example.com",
    ],
)
def test_normalize_channel_ref_rejects_bad_input(raw):
    with pytest.raises(ValueError):
        normalize_channel_ref(raw)


def test_parse_channel_input_single_link_without_pipes():
    assert _parse_channel_input("https://t.me/meteora_news") == ("@meteora_news", "", "meteora_news", None)
    assert _parse_channel_input("@meteora_news") == ("@meteora_news", "", "meteora_news", None)
    assert _parse_channel_input("-1001234567890") == ("-1001234567890", "", None, None)


def test_parse_channel_input_link_with_title():
    assert _parse_channel_input("https://t.me/meteora_news | Meteora News") == (
        "@meteora_news", "Meteora News", "meteora_news", None
    )
    assert _parse_channel_input("@meteora_news | Meteora News") == (
        "@meteora_news", "Meteora News", "meteora_news", None
    )


def test_parse_channel_input_full_format_kept():
    parsed = _parse_channel_input("-1001234567890 | Meteora | @meteora_news | https://t.me/+abc")
    assert parsed == ("-1001234567890", "Meteora", "meteora_news", "https://t.me/+abc")


def test_parse_channel_input_rejects_private_invite_link_as_chat_id():
    with pytest.raises(ValueError, match="Taklif havolasi"):
        _parse_channel_input("https://t.me/+AbCdEfGh | Yopiq kanal")
    with pytest.raises(ValueError, match="Taklif havolasi"):
        _parse_channel_input("https://t.me/+AbCdEfGh")


def test_parse_channel_input_rejects_empty_fields_and_too_many_parts():
    with pytest.raises(ValueError):
        _parse_channel_input("| Nomi")
    with pytest.raises(ValueError):
        _parse_channel_input("a | b | c | d | e")


# ===========================================================================
# _resolve_channel
# ===========================================================================
async def test_resolve_channel_returns_numeric_id_and_canonical_data():
    bot = FakeBot()
    bot.chats["@meteora_news"] = make_channel_chat()
    bot.member_status[(CHANNEL_ID, bot.id)] = "administrator"

    result = await _resolve_channel(bot, "@meteora_news", "", "meteora_news", None)
    assert result == (str(CHANNEL_ID), "Meteora News", "meteora_news", "https://t.me/meteora_news")
    assert bot.member_calls == [(CHANNEL_ID, bot.id)]


async def test_resolve_channel_requires_bot_admin_rights():
    bot = FakeBot()
    bot.chats["@meteora_news"] = make_channel_chat()
    bot.member_status[(CHANNEL_ID, bot.id)] = "left"

    with pytest.raises(ValueError, match="administrator emas"):
        await _resolve_channel(bot, "@meteora_news", "", "meteora_news", None)


async def test_resolve_channel_raises_when_chat_not_found():
    bot = FakeBot()
    with pytest.raises(ValueError, match="topilmadi"):
        await _resolve_channel(bot, "@noma_lum", "", None, None)


async def test_resolve_channel_rejects_private_user_chat():
    bot = FakeBot()
    bot.chats["@oddiy_user"] = make_channel_chat(chat_id=555, title=None, username="oddiy_user", chat_type="private")
    bot.member_status[(555, bot.id)] = "administrator"

    with pytest.raises(ValueError, match="kanal yoki guruhga"):
        await _resolve_channel(bot, "@oddiy_user", "", None, None)


# ===========================================================================
# FSM: channel_add / channel_edit
# ===========================================================================
async def test_channel_add_accepts_plain_public_link(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    bot.chats["@meteora_news"] = make_channel_chat()
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(make_admin_message("https://t.me/meteora_news"), state, repo, bot)

    channels = await repo.list_required_channels()
    assert len(channels) == 1
    assert channels[0]["chat_id"] == str(CHANNEL_ID)
    assert channels[0]["title"] == "Meteora News"
    assert channels[0]["username"] == "meteora_news"
    assert channels[0]["invite_link"] == "https://t.me/meteora_news"
    assert state.cleared is True
    assert "Kanal qo‘shildi" in answers[-1]["text"]
    assert str(CHANNEL_ID) in answers[-1]["text"]


async def test_channel_add_full_format_keeps_admin_invite_link(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    bot.chats[CHANNEL_ID] = make_channel_chat(invite_link="https://t.me/+botlink")
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(
        make_admin_message(f"{CHANNEL_ID} | Meteora | @meteora_news | https://t.me/+abc"), state, repo, bot
    )

    channels = await repo.list_required_channels()
    assert len(channels) == 1
    assert channels[0]["chat_id"] == str(CHANNEL_ID)
    assert channels[0]["invite_link"] == "https://t.me/+abc"
    assert channels[0]["title"] == "Meteora News"
    assert state.cleared is True
    assert "Kanal qo‘shildi" in answers[-1]["text"]


async def test_channel_add_uses_chat_invite_link_when_admin_did_not_give_one(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    bot.chats[CHANNEL_ID] = make_channel_chat(invite_link="https://t.me/+botlink")
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(make_admin_message(str(CHANNEL_ID)), state, repo, bot)

    channels = await repo.list_required_channels()
    assert len(channels) == 1
    assert channels[0]["invite_link"] == "https://t.me/+botlink"


async def test_channel_add_rejects_private_invite_link_without_chat_id(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(make_admin_message("https://t.me/+AbCdEfGh"), state, repo, bot)

    assert await repo.list_required_channels() == []
    assert state.cleared is False
    assert "Taklif havolasi" in answers[-1]["text"]


async def test_channel_add_rejects_when_bot_not_admin(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch, status="left")
    bot.chats["@meteora_news"] = make_channel_chat()
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(make_admin_message("https://t.me/meteora_news"), state, repo, bot)

    assert await repo.list_required_channels() == []
    assert state.cleared is False
    assert "administrator emas" in answers[-1]["text"]


async def test_channel_add_rejects_unknown_channel(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    state = FakeState({"action": "channel_add"})

    await admin_fsm_text_handler(make_admin_message("@noma_lum_kanal"), state, repo, bot)

    assert await repo.list_required_channels() == []
    assert state.cleared is False
    assert "topilmadi" in answers[-1]["text"]


async def test_channel_edit_accepts_link_and_normalizes_channel(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    bot.chats["@meteora_news"] = make_channel_chat()
    old_id = await repo.add_required_channel("https://t.me/meteora_news", "Eski nom", None, None, OWNER_ID)
    state = FakeState({"action": "channel_edit", "channel_id": old_id})

    await admin_fsm_text_handler(make_admin_message("https://t.me/meteora_news"), state, repo, bot)

    channel = await repo.get_required_channel(old_id)
    assert channel["chat_id"] == str(CHANNEL_ID)
    assert channel["title"] == "Meteora News"
    assert channel["username"] == "meteora_news"
    assert channel["invite_link"] == "https://t.me/meteora_news"
    assert state.cleared is True
    assert "yangilandi" in answers[-1]["text"]


async def test_channel_edit_reports_duplicate_chat_id(repo, monkeypatch):
    bot, answers = setup_admin_bot(monkeypatch)
    bot.chats[CHANNEL_ID] = make_channel_chat()
    await repo.add_required_channel(str(CHANNEL_ID), "Birinchi", "meteora_news", None, OWNER_ID)
    second_id = await repo.add_required_channel("-1009999999999", "Ikkinchi", None, None, OWNER_ID)
    state = FakeState({"action": "channel_edit", "channel_id": second_id})

    await admin_fsm_text_handler(make_admin_message(str(CHANNEL_ID)), state, repo, bot)

    assert state.cleared is False
    assert "allaqachon qo‘shilgan" in answers[-1]["text"]
