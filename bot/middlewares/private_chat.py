"""Bot faqat shaxsiy chatlarda javob berishi uchun middleware."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject


class PrivateChatMiddleware(BaseMiddleware):
    """Guruh va kanallardagi update'larni handlerlargacha o'tkazmaydi.

    Bot guruh/kanalga qo'shilganda ham, odamlar u yerda yozganda ham hech qanday
    xabar, menyu yoki obuna taklifi yubormasligi uchun eng tashqi qatlamda turadi.
    """

    @staticmethod
    def _is_private_chat(event: TelegramObject) -> bool:
        if isinstance(event, CallbackQuery):
            message = event.message
            chat = getattr(message, "chat", None) if message is not None else None
        elif isinstance(event, Message):
            chat = event.chat
        else:
            chat = getattr(event, "chat", None)
        return chat is not None and str(getattr(chat, "type", "") or "").lower() == "private"

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not self._is_private_chat(event):
            return None
        return await handler(event, data)
