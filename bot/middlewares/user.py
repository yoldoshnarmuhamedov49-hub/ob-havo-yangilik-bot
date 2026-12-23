"""Foydalanuvchilarni bazada avtomatik ro‘yxatdan o‘tkazish."""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

logger = logging.getLogger(__name__)


class UserSyncMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        repo = data.get("repo")
        if user is not None and repo is not None and not user.is_bot:
            try:
                await repo.ensure_user(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    language_code=user.language_code,
                )
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Foydalanuvchini sinxronlashda xato: %s", type(exc).__name__)
        return await handler(event, data)
