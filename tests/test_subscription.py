"""Majburiy obuna middleware testlari: tekshiruv, keshlash, xatolar va istisnolar."""
from __future__ import annotations

from datetime import datetime, timezone

from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, User

from bot.middlewares.subscription import (
    SubscriptionMiddleware,
    _channel_link,
    _chat_target,
    build_subscription_prompt,
)
from tests.conftest import OTHER_USER_ID, OWNER_ID, USER_ID, FakeBot

CHANNEL_CHAT_ID = "-1001234567890"


def make_message(user_id: int, text: str, *, is_bot: bool = False) -> Message:
    return Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=user_id, type="private"),
        from_user=User(id=user_id, is_bot=is_bot, first_name="Test"),
        text=text,
    )


def make_callback(user_id: int, data: str, *, with_message: bool = True) -> CallbackQuery:
    kwargs = {}
    if with_message:
        kwargs["message"] = make_message(user_id, "eski xabar")
    return CallbackQuery(
        id="cb-1",
        from_user=User(id=user_id, is_bot=False, first_name="Test"),
        chat_instance="ci-1",
        data=data,
        **kwargs,
    )


async def add_channel(repo, *, chat_id: str = CHANNEL_CHAT_ID, title: str = "Meteora Kanali",
                      username: str | None = "meteora_kanal", invite_link: str | None = None) -> int:
    return await repo.add_required_channel(chat_id, title, username, invite_link, OWNER_ID)


# ===========================================================================
# Yordamchi funksiyalar
# ===========================================================================
def test_chat_target_and_channel_link():
    assert _chat_target("-1001234567890") == -1001234567890
    assert _chat_target("  -100 ") == -100
    assert _chat_target("@meteora_kanal") == "@meteora_kanal"
    # Eski yozuvlardagi havola ko‘rinishidagi chat_id ham to‘g‘ri normallashtiriladi.
    assert _chat_target("https://t.me/meteora_kanal") == "@meteora_kanal"
    assert _chat_target("t.me/meteora_kanal") == "@meteora_kanal"
    assert _chat_target("https://t.me/c/1234567890/45") == -1001234567890
    assert _chat_target("https://t.me/+AbCd") == "https://t.me/+AbCd"
    assert _channel_link({"username": "@meteora_kanal"}) == "https://t.me/meteora_kanal"
    assert _channel_link({"username": None, "invite_link": "https://t.me/+AbCd"}) == "https://t.me/+AbCd"
    assert _channel_link({"username": "kanal", "invite_link": "tg://resolve?domain=kanal"}) == "tg://resolve?domain=kanal"
    assert _channel_link({"username": None, "invite_link": None}) is None


def test_build_subscription_prompt_lists_channels_and_check_button():
    text, markup = build_subscription_prompt([
        {"title": "Birinchi kanal", "chat_id": "-1001", "username": "birinchi", "status": "pending"},
        {"title": "Ikkinchi kanal", "chat_id": "@ikkinchi", "username": None, "invite_link": "https://t.me/+xyz", "status": "error"},
        {"title": "Uchinchi", "chat_id": "-1003", "username": None, "status": "pending"},
    ])
    assert "Birinchi kanal" in text and "Ikkinchi kanal" in text and "Uchinchi" in text
    assert "Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz" in text
    assert "Hali obuna bo‘lmagansiz" in text
    assert "Tekshirishda xatolik yuz berdi" in text
    assert "sub:check" in text or "Tekshirish" in text

    rows = markup.inline_keyboard
    url_buttons = [b for row in rows for b in row if b.url]
    assert [b.url for b in url_buttons] == ["https://t.me/birinchi", "https://t.me/+xyz"]
    assert rows[-1][0].callback_data == "sub:check"


# ===========================================================================
# check_user
# ===========================================================================
async def test_check_user_without_channels_is_open(repo):
    await repo.ensure_user(USER_ID)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is True and pending == []
    assert bot.member_calls == []


async def test_check_user_admin_is_exempt_even_with_channels(repo):
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    ok, pending = await mw.check_user(bot, OWNER_ID)
    assert ok is True and pending == []
    assert bot.member_calls == []


async def test_check_user_pending_then_subscribed_and_left_is_detected(repo):
    await repo.ensure_user(USER_ID)
    channel_id = await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()

    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False
    assert len(pending) == 1 and pending[0]["status"] == "pending" and pending[0]["title"] == "Meteora Kanali"
    assert bot.member_calls == [(int(CHANNEL_CHAT_ID), USER_ID)]
    subs = await repo.get_user_subscriptions(USER_ID)
    assert subs[channel_id]["status"] == "pending"

    # Obuna bo‘lgach, keyingi murojaatda darhol o‘tadi (eski "pending" keshi yo‘q).
    bot.member_status[(int(CHANNEL_CHAT_ID), USER_ID)] = "member"
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is True and pending == []
    assert len(bot.member_calls) == 2
    assert (await repo.get_user_subscriptions(USER_ID))[channel_id]["status"] == "subscribed"

    # Guruh/kanaldan chiqib ketsa, keyingi murojaatdayoq bloklanadi.
    bot.member_status[(int(CHANNEL_CHAT_ID), USER_ID)] = "left"
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False
    assert len(pending) == 1 and pending[0]["status"] == "pending"
    assert len(bot.member_calls) == 3
    assert (await repo.get_user_subscriptions(USER_ID))[channel_id]["status"] == "pending"

    # force=True ham jonli tekshiradi va obuna tasdiqlansa o‘tkazadi.
    for status in ("administrator", "creator", "owner"):
        bot.member_status[(int(CHANNEL_CHAT_ID), USER_ID)] = status
        ok, pending = await mw.check_user(bot, USER_ID, force=True)
        assert ok is True and pending == [], status
        assert (await repo.get_user_subscriptions(USER_ID))[channel_id]["status"] == "subscribed"
    assert len(bot.member_calls) == 6  # dastlabki + member + left + administrator + creator + owner


async def test_check_user_restricted_with_is_member_counts_as_subscribed(repo):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()

    async def restricted(chat_id, user_id):
        return type("Member", (), {"status": "restricted", "is_member": True})()

    bot.get_chat_member = restricted
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is True and pending == []

    async def restricted_not_member(chat_id, user_id):
        return type("Member", (), {"status": "restricted", "is_member": False})()

    mw2 = SubscriptionMiddleware(repo)
    bot.get_chat_member = restricted_not_member
    ok, pending = await mw2.check_user(bot, USER_ID, force=True)
    assert ok is False and pending[0]["status"] == "pending"


async def test_check_user_multiple_channels_and_disabled_one(repo):
    await repo.ensure_user(USER_ID)
    first = await add_channel(repo, chat_id="-1001", title="Birinchi", username="birinchi")
    second = await add_channel(repo, chat_id="-1002", title="Ikkinchi", username="ikkinchi")
    disabled = await add_channel(repo, chat_id="-1003", title="O‘chirilgan", username="uchinchi")
    await repo.toggle_required_channel(disabled)

    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    bot.member_status[(-1001, USER_ID)] = "member"
    bot.member_status[(-1002, USER_ID)] = "left"

    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False
    assert [p["title"] for p in pending] == ["Ikkinchi"]
    called_chats = {call[0] for call in bot.member_calls}
    assert called_chats == {-1001, -1002}  # o‘chirilgan kanal tekshirilmaydi
    subs = await repo.get_user_subscriptions(USER_ID)
    assert subs[first]["status"] == "subscribed" and subs[second]["status"] == "pending"
    assert disabled not in subs

    # Ikkinchisiga ham obuna bo‘lsa — hammasi joyida.
    bot.member_status[(-1002, USER_ID)] = "member"
    ok, pending = await mw.check_user(bot, USER_ID, force=True)
    assert ok is True and pending == []


async def test_check_user_channel_error_notifies_admins_once_and_blocks(repo, db):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo, result_cache_seconds=0.0)
    bot = FakeBot()
    bot.member_error = RuntimeError("tarmoq uzildi")

    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False
    assert pending[0]["status"] == "error"
    admin_messages = [m for m in bot.messages if m["chat_id"] == OWNER_ID]
    assert len(admin_messages) == 1
    assert "Majburiy obuna tekshiruvida xatolik" in admin_messages[0]["text"]
    assert "Meteora Kanali" in admin_messages[0]["text"]
    # Xato holati keshlanadi — keyingi urinishda bot qayta chaqirilmaydi va admin bezovta qilinmaydi.
    calls_after_first = len(bot.member_calls)
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False and pending[0]["status"] == "error"
    assert len(bot.member_calls) == calls_after_first
    assert len([m for m in bot.messages if m["chat_id"] == OWNER_ID]) == 1


async def test_check_user_retry_after_error_reported(repo):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()

    async def flood(chat_id, user_id):
        raise TelegramRetryAfter(SendMessage(chat_id=chat_id, text="x"), "Too Many Requests", retry_after=7)

    bot.get_chat_member = flood
    status, error_text = await mw._check_channel(bot, (await repo.list_required_channels())[0], USER_ID)
    assert status == "error" and error_text == "Juda ko‘p so‘rov (retry_after=7)"
    assert any(m["chat_id"] == OWNER_ID and "Juda ko‘p so‘rov" in m["text"] for m in bot.messages)


async def test_check_user_error_notifies_only_active_admins(repo):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    await repo.set_admin(OTHER_USER_ID, "moderator", OWNER_ID)
    await repo.toggle_admin_active(OTHER_USER_ID)  # o‘chirilgan admin

    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    bot.member_error = RuntimeError("xato")
    ok, pending = await mw.check_user(bot, USER_ID)
    assert ok is False and pending[0]["status"] == "error"
    recipients = {m["chat_id"] for m in bot.messages}
    assert recipients == {OWNER_ID}


# ===========================================================================
# __call__ — middleware kirish nuqtasi
# ===========================================================================
async def _run_mw(mw: SubscriptionMiddleware, event, bot: FakeBot, handler_calls: list, user_id: int):
    async def handler(ev, data):
        handler_calls.append(ev)
        return "handled"

    data = {
        "bot": bot,
        "event_from_user": event.from_user,
        "repo": mw.repo,
    }
    return await mw(handler, event, data)


async def test_call_exempts_start_help_and_sub_check(repo, monkeypatch):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    answers: list[dict] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(Message, "answer", fake_answer)
    monkeypatch.setattr(CallbackQuery, "answer", fake_answer)

    for update in (make_message(USER_ID, "/start"), make_message(USER_ID, "/help"), make_callback(USER_ID, "sub:check")):
        calls: list = []
        assert await _run_mw(mw, update, bot, calls, USER_ID) == "handled"
        assert len(calls) == 1
    # Hech qanday obuna tekshiruvi yoki taklifi bo‘lmadi.
    assert bot.member_calls == [] and bot.messages == [] and answers == []


async def test_call_non_subscriber_message_gets_prompt_not_handler(repo, monkeypatch):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    answers: list[dict] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(Message, "answer", fake_answer)

    calls: list = []
    result = await _run_mw(mw, make_message(USER_ID, "🌤 Hozirgi ob-havo"), bot, calls, USER_ID)
    assert result is None and calls == []
    assert len(answers) == 1
    assert "Botdan foydalanish uchun quyidagi kanallarga obuna bo‘ling" in answers[0]["text"]
    assert "Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz" in answers[0]["text"]
    assert answers[0]["text"] == "x" or answers[0]["reply_markup"] is not None


async def test_call_non_subscriber_callback_sends_prompt_via_bot(repo, monkeypatch):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    answers: list[dict] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(CallbackQuery, "answer", fake_answer)

    calls: list = []
    result = await _run_mw(mw, make_callback(USER_ID, "weather:now", with_message=True), bot, calls, USER_ID)
    assert result is None and calls == []
    assert len(answers) == 1 and answers[0]["show_alert"] is True
    assert answers[0]["text"] == "❌ Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz."
    assert len(bot.messages) == 1
    assert bot.messages[0]["chat_id"] == USER_ID
    assert "obuna" in bot.messages[0]["text"].lower()
    assert bot.messages[0]["reply_markup"] is not None

    # Xabar obyekti bo‘lmagan callback (masalan, inline xabar) — faqat alert.
    bot.messages.clear()
    answers.clear()
    result = await _run_mw(mw, make_callback(USER_ID, "weather:now", with_message=False), bot, calls, USER_ID)
    assert result is None and len(answers) == 1 and bot.messages == []


async def test_call_subscribed_user_reaches_handler(repo, monkeypatch):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    bot.member_status[(int(CHANNEL_CHAT_ID), USER_ID)] = "member"
    answers: list[dict] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(Message, "answer", fake_answer)

    calls: list = []
    result = await _run_mw(mw, make_message(USER_ID, "🌤 Hozirgi ob-havo"), bot, calls, USER_ID)
    assert result == "handled" and len(calls) == 1
    assert answers == [] and bot.messages == []

    # Obuna bekor qilinsa — kesh kutilmasdan, keyingi xabardayoq bloklanadi.
    bot.member_status[(int(CHANNEL_CHAT_ID), USER_ID)] = "left"
    calls.clear()
    result = await _run_mw(mw, make_message(USER_ID, "🌤 Hozirgi ob-havo"), bot, calls, USER_ID)
    assert result is None and calls == []
    assert len(answers) == 1
    assert "Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz" in answers[0]["text"]


async def test_call_admin_bypasses_subscription(repo, monkeypatch):
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()

    async def fake_answer(self, text=None, **kwargs):
        raise AssertionError("Admin uchun javob kerak emas")

    monkeypatch.setattr(Message, "answer", fake_answer)
    calls: list = []
    result = await _run_mw(mw, make_message(OWNER_ID, "🌤 Hozirgi ob-havo"), bot, calls, OWNER_ID)
    assert result == "handled" and len(calls) == 1 and bot.member_calls == []


async def test_call_non_admin_admin_command_refused(repo, monkeypatch):
    await repo.ensure_user(USER_ID)
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    answers: list[dict] = []

    async def fake_answer(self, text=None, **kwargs):
        answers.append({"text": text, **kwargs})
        return None

    monkeypatch.setattr(Message, "answer", fake_answer)

    calls: list = []
    result = await _run_mw(mw, make_message(USER_ID, "/admin"), bot, calls, USER_ID)
    assert result is None and calls == []
    assert answers and "faqat administratorlar uchun" in answers[0]["text"]
    # Obuna taklifi yuborilmaydi va getChatMember chaqirilmaydi.
    assert bot.member_calls == [] and bot.messages == []


async def test_call_ignores_bots_and_missing_context(repo):
    await add_channel(repo)
    mw = SubscriptionMiddleware(repo)
    bot = FakeBot()
    calls: list = []

    async def handler(ev, data):
        calls.append(ev)
        return "handled"

    # Bot foydalanuvchisi
    bot_msg = make_message(555, "/start", is_bot=True)
    assert await mw(handler, bot_msg, {"bot": bot, "event_from_user": bot_msg.from_user}) == "handled"
    # bot yoki event_from_user yo‘q
    msg = make_message(USER_ID, "salom")
    assert await mw(handler, msg, {}) == "handled"
    assert await mw(handler, msg, {"bot": bot}) == "handled"
    assert len(calls) == 3 and bot.member_calls == []
