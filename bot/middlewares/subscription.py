"""Majburiy kanallarga obunani tekshirish middleware qatlami."""
from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from database.repository import Repository
from utils.helpers import esc, normalize_channel_ref
from utils.time_utils import now_utc, parse_utc

logger = logging.getLogger(__name__)

MEMBER_STATUSES = {"member", "administrator", "creator", "owner"}
SKIPPED_CALLBACKS = {"sub:check"}


def _channel_link(channel: dict[str, Any]) -> str | None:
    invite = str(channel.get("invite_link") or "").strip()
    if invite.startswith(("http://", "https://", "tg://")):
        return invite
    username = str(channel.get("username") or "").strip().lstrip("@")
    if username:
        return f"https://t.me/{username}"
    return None


def _chat_target(chat_id: Any) -> int | str:
    text = str(chat_id).strip()
    if text.lstrip("-").isdigit():
        return int(text)
    try:
        normalized, _ = normalize_channel_ref(text)
    except ValueError:
        return text
    return int(normalized) if normalized.lstrip("-").isdigit() else normalized


def build_subscription_prompt(pending: list[dict[str, Any]]) -> tuple[str, InlineKeyboardMarkup]:
    """Obuna bo‘lmagan foydalanuvchi uchun matn va inline klaviatura."""
    lines = [
        "🔐 <b>Botdan foydalanish uchun quyidagi kanallarga obuna bo‘ling:</b>",
    ]
    if any(str(channel.get("status") or "") != "error" for channel in pending):
        lines.append("❌ <b>Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz.</b>")
    lines.append("")
    rows: list[list[InlineKeyboardButton]] = []
    for idx, channel in enumerate(pending, start=1):
        title = str(channel.get("title") or channel.get("chat_id") or "Kanal")
        status = channel.get("status")
        if status == "error":
            state_text = "⚠️ Tekshirishda xatolik yuz berdi (keyinroq qayta urinib ko‘ring)"
        else:
            state_text = "❌ Hali obuna bo‘lmagansiz"
        lines.append(f"{idx}. <b>{esc(title)}</b> — {state_text}")
        link = _channel_link(channel)
        if link:
            rows.append([InlineKeyboardButton(text=f"➕ {title[:40]}", url=link)])
    lines.extend(
        [
            "",
            "Obuna bo‘lgach, «✅ Tekshirish» tugmasini bosing.",
            "ℹ️ Administratorlar uchun bu tekshiruv qo‘llanilmaydi.",
        ]
    )
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="sub:check")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


class SubscriptionMiddleware(BaseMiddleware):
    """Majburiy obuna: getChatMember orqali tekshiradi, adminlarni chetlab o‘tadi.

    - Obuna holati har bir murojaatda Telegramdan qayta tekshiriladi: foydalanuvchi
      guruh/kanaldan chiqib ketgan bo‘lsa, keyingi xabaridayoq bloklanadi.
    - Faqat Telegram API xatosi (`error`) `error_cache_minutes` davomida keshlanadi,
      shunda uzilish paytida har bir xabar uchun qayta so‘rov yuborilmaydi.
    - Tekshirishda API xatosi yuz bersa, foydalanuvchi o‘tkazilmaydi va barcha
      faol adminlarga xabar beriladi (bir xil xato uchun takroriy spam yo‘q).
    """

    def __init__(
        self,
        repo: Repository,
        result_cache_seconds: float = 0.0,
        error_cache_minutes: int = 5,
        error_notify_cooldown: int = 300,
    ) -> None:
        super().__init__()
        self.repo = repo
        self.result_cache_seconds = result_cache_seconds
        self.error_cache_minutes = error_cache_minutes
        self.error_notify_cooldown = error_notify_cooldown
        self._result_cache: dict[int, tuple[float, bool, list[dict[str, Any]]]] = {}
        self._error_notified: dict[tuple[str, str], float] = {}

    # ------------------------------------------------------------------
    # Telegram tekshiruvi
    # ------------------------------------------------------------------
    async def _notify_admins_about_error(self, bot: Any, channel: dict[str, Any], error_text: str) -> None:
        key = (str(channel.get("id") or channel.get("chat_id")), error_text[:80])
        now = time.monotonic()
        if now - self._error_notified.get(key, -1e9) < self.error_notify_cooldown:
            return
        self._error_notified[key] = now
        logger.error("Obuna tekshirishda xatolik (kanal %s): %s", channel.get("chat_id"), error_text)
        try:
            admins = await self.repo.list_admins()
        except Exception:
            return
        text = (
            "⚠️ <b>Majburiy obuna tekshiruvida xatolik</b>\n\n"
            f"📢 Kanal: <b>{esc(channel.get('title') or channel.get('chat_id') or '—')}</b>\n"
            f"🆔 Chat ID: <code>{esc(channel.get('chat_id') or '—')}</code>\n"
            f"❗ Xato: <code>{esc(error_text[:200])}</code>\n\n"
            "Iltimos, bot kanalda administrator ekanini va chat_id to‘g‘riligini tekshiring."
        )
        for admin in admins:
            if not int(admin.get("is_active") or 0):
                continue
            try:
                await bot.send_message(chat_id=int(admin["user_id"]), text=text, disable_web_page_preview=True)
            except Exception:
                continue

    async def _check_channel(self, bot: Any, channel: dict[str, Any], user_id: int) -> tuple[str, str | None]:
        """Bitta kanal uchun holat qaytaradi: ('subscribed'|'pending'|'error', xato matni)."""
        target = _chat_target(channel.get("chat_id"))
        try:
            member = await bot.get_chat_member(chat_id=target, user_id=user_id)
            status = str(getattr(member, "status", "") or "").lower()
            if status in MEMBER_STATUSES:
                return "subscribed", None
            if status == "restricted" and bool(getattr(member, "is_member", False)):
                return "subscribed", None
            return "pending", None
        except TelegramRetryAfter as exc:
            error_text = f"Juda ko‘p so‘rov (retry_after={getattr(exc, 'retry_after', '?')})"
            await self._notify_admins_about_error(bot, channel, error_text)
            return "error", error_text
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            error_text = str(exc)[:190]
            await self._notify_admins_about_error(bot, channel, error_text)
            return "error", error_text
        except Exception as exc:  # tarmoq xatolari
            error_text = f"{type(exc).__name__}: {str(exc)[:150]}"
            await self._notify_admins_about_error(bot, channel, error_text)
            return "error", error_text

    async def check_user(self, bot: Any, user_id: int, force: bool = False) -> tuple[bool, list[dict[str, Any]]]:
        """Foydalanuvchi barcha faol kanallarga obuna bo‘lganini tekshiradi.

        Qaytaradi: (obuna_to‘liqmi, obuna_bo‘lmagan_kanallar_ro‘yxati).
        Adminlar uchun har doim True.
        """
        if await self.repo.is_admin(user_id):
            return True, []
        channels = await self.repo.list_required_channels(enabled_only=True)
        if not channels:
            return True, []

        now_mono = time.monotonic()
        if not force and self.result_cache_seconds > 0:
            cached = self._result_cache.get(user_id)
            if cached and (now_mono - cached[0]) < self.result_cache_seconds:
                return cached[1], cached[2]

        if force:
            # Barcha kanallarni qaytadan tekshirish
            subs: dict[int, dict[str, Any]] = {}
        else:
            subs = await self.repo.get_user_subscriptions(user_id)

        pending: list[dict[str, Any]] = []
        now = now_utc()
        for channel in channels:
            channel_id = int(channel["id"])
            sub = subs.get(channel_id)
            if sub and not force and str(sub.get("status") or "") == "error" and sub.get("checked_at"):
                checked = parse_utc(sub.get("checked_at"))
                if checked and (now - checked).total_seconds() < self.error_cache_minutes * 60:
                    pending.append({**channel, "status": "error"})
                    continue
            status, _ = await self._check_channel(bot, channel, user_id)
            await self.repo.set_subscription_status(user_id, channel_id, status)
            if status == "subscribed":
                continue
            pending.append({**channel, "status": status})

        all_ok = not pending
        self._result_cache[user_id] = (now_mono, all_ok, pending)
        return all_ok, pending

    def invalidate(self, user_id: int) -> None:
        self._result_cache.pop(int(user_id), None)

    # ------------------------------------------------------------------
    # Foydalanuvchiga obuna taklifini yuborish
    # ------------------------------------------------------------------
    async def send_prompt(self, event: TelegramObject, pending: list[dict[str, Any]], bot: Any) -> None:
        text, markup = build_subscription_prompt(pending)
        if isinstance(event, CallbackQuery):
            try:
                await event.answer("❌ Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz.", show_alert=True)
            except Exception:
                pass
            if event.message is not None:
                try:
                    await bot.send_message(chat_id=event.from_user.id, text=text, reply_markup=markup, disable_web_page_preview=True)
                except Exception:
                    logger.warning("Obuna taklifini yuborib bo‘lmadi")
        elif isinstance(event, Message):
            try:
                await event.answer(text, reply_markup=markup, disable_web_page_preview=True)
            except Exception:
                logger.warning("Obuna taklifini yuborib bo‘lmadi")

    # ------------------------------------------------------------------
    # Middleware kirish nuqtasi
    # ------------------------------------------------------------------
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        bot = data.get("bot")
        repo = data.get("repo") or self.repo
        user = data.get("event_from_user")
        if bot is None or user is None or getattr(user, "is_bot", False):
            return await handler(event, data)
        user_id = int(user.id)

        if await repo.is_admin(user_id):
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            if event.data in SKIPPED_CALLBACKS:
                return await handler(event, data)
        elif isinstance(event, Message):
            text = event.text or ""
            if text.startswith("/start") or text.startswith("/help"):
                return await handler(event, data)
            if text == "/admin" or text.startswith("/admin ") or text.startswith("/admin@"):
                # Admin bo‘lmaganlar uchun oddiy javob
                await event.answer("⛔ Bu bo‘lim faqat administratorlar uchun.")
                return None

        ok, pending = await self.check_user(bot, user_id)
        if ok:
            return await handler(event, data)
        await self.send_prompt(event, pending, bot)
        return None
