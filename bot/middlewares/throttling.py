"""Foydalanuvchi so‘rovlarini cheklash (flood/spam himoyasi)."""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject


class ThrottlingMiddleware(BaseMiddleware):
    """Har bir foydalanuvchi uchun minimal oraliqni ta’minlaydi."""

    def __init__(self, message_interval: float = 1.0, callback_interval: float = 0.5) -> None:
        super().__init__()
        self.message_interval = message_interval
        self.callback_interval = callback_interval
        self._last: dict[tuple[int, str], float] = {}
        self._last_cleanup = time.monotonic()

    def _cleanup(self, now: float) -> None:
        if now - self._last_cleanup < 300:
            return
        cutoff = now - 600
        self._last = {k: v for k, v in self._last.items() if v >= cutoff}
        self._last_cleanup = now

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None or getattr(user, "is_bot", False):
            return await handler(event, data)
        is_callback = isinstance(event, CallbackQuery)
        interval = self.callback_interval if is_callback else self.message_interval
        key = (int(user.id), "cb" if is_callback else "msg")
        now = time.monotonic()
        self._cleanup(now)
        last = self._last.get(key)
        if last is not None and (now - last) < interval:
            if is_callback:
                try:
                    await event.answer("⏳ Iltimos, biroz kuting...", show_alert=False)
                except Exception:
                    pass
            return None
        self._last[key] = now
        return await handler(event, data)
