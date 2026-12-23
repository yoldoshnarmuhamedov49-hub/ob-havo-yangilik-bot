"""Yangi tuzatishlar va qo‘shimcha imkoniyatlar uchun testlar."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from bot.handlers.admin import _build_broadcast_markup, _parse_broadcast_content
from bot.handlers.common import settings_summary_text
from bot.keyboards.admin import admin_channel_detail_keyboard, admin_news_detail_keyboard, admin_news_keyboard, admin_user_detail_keyboard
from bot.keyboards.inline import forecast_days_keyboard, settings_inline
from bot.keyboards.main_menu import main_menu_keyboard
from bot.middlewares.subscription import SubscriptionMiddleware
from config import Settings
from services.api_client import ApiClient, ApiError
from utils.constants import MAIN_MENU_BUTTONS


def test_main_menu_has_all_14_buttons():
    markup = main_menu_keyboard(is_admin=False)
    texts = [btn.text for row in markup.keyboard for btn in row]
    assert len(texts) == 14
    for expected in MAIN_MENU_BUTTONS:
        assert expected in texts


def test_forecast_days_keyboard_has_3_7_14():
    markup = forecast_days_keyboard(active_days=3)
    buttons = [btn for row in markup.inline_keyboard for btn in row]
    assert [b.callback_data for b in buttons] == ["fc:days:3", "fc:days:7", "fc:days:14"]
    assert buttons[0].text.startswith("✅ ")


def test_settings_inline_has_change_city_button():
    markup = settings_inline({"units": "metric", "notify_enabled": 1})
    callbacks = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert "set:city" in callbacks


def test_settings_summary_escapes_city_html():
    text = settings_summary_text({"units": "metric", "notify_enabled": 1}, {"city_name": "<script>X</script>"})
    assert "<script>" not in text
    assert "&lt;script&gt;X&lt;/script&gt;" in text


def test_broadcast_button_parser_and_markup():
    raw = "Salom!\n[[Batafsil | https://example.com]]\n[[Yomon | javascript:alert(1)]]"
    clean, buttons = _parse_broadcast_content(raw)
    assert "Salom!" in clean
    assert "[[Batafsil" not in clean
    assert buttons == [{"text": "Batafsil", "url": "https://example.com"}]
    markup = _build_broadcast_markup(buttons)
    assert markup is not None
    assert markup.inline_keyboard[0][0].url == "https://example.com"


def test_admin_keyboards_include_new_actions():
    u_kb = admin_user_detail_keyboard(42, is_blocked=False, is_admin=False)
    assert "adm:umsg:42" in [b.callback_data for row in u_kb.inline_keyboard for b in row]

    c_kb = admin_channel_detail_keyboard(7)
    assert "adm:chedit:7" in [b.callback_data for row in c_kb.inline_keyboard for b in row]

    n_kb = admin_news_keyboard([], news_enabled=False)
    n_cbs = [b.callback_data for row in n_kb.inline_keyboard for b in row]
    assert "adm:newstog" in n_cbs
    assert "adm:nsend" in n_cbs

    nd_kb = admin_news_detail_keyboard(3)
    assert "adm:nedit:3" in [b.callback_data for row in nd_kb.inline_keyboard for b in row]


async def test_api_client_retry_exhaustion_raises_api_error_not_attribute_error(repo, tmp_path):
    settings = Settings(
        bot_token="123456789:AAH_test_token_abcdefghij",
        admin_ids=(1,),
        data_dir=tmp_path / "data",
        env="test",
    )
    client = ApiClient(settings, repo)

    class _FakeResp:
        status = 503

        async def text(self, errors="ignore"):
            return "service unavailable"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    fake_session = MagicMock(spec=aiohttp.ClientSession)
    fake_session.closed = False
    fake_session.get = MagicMock(return_value=_FakeResp())
    client._session = fake_session

    with pytest.raises(ApiError) as exc_info:
        await client.get_json("weather", "https://example.test/api", use_cache=False, stale_ok=False, retries=1)
    assert exc_info.value.status == 503
    assert "HTTP 503" in str(exc_info.value)


async def test_subscription_middleware_blocks_admin_command_with_args(repo):
    from aiogram.types import Message

    mw = SubscriptionMiddleware(repo)
    msg = MagicMock(spec=Message)
    msg.text = "/admin stats"
    msg.answer = AsyncMock()
    user = MagicMock()
    user.id = 555666
    user.is_bot = False
    handler = AsyncMock()
    await mw(handler, msg, {"bot": MagicMock(), "repo": repo, "event_from_user": user})
    handler.assert_not_awaited()
    msg.answer.assert_awaited_once()
