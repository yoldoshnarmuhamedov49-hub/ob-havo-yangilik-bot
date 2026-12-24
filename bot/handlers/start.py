"""Start, yordam, obuna tekshiruvi va umumiy navigatsiya handlerlari."""
from __future__ import annotations

from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import safe_answer
from bot.keyboards.main_menu import main_menu_keyboard
from bot.middlewares.subscription import build_subscription_prompt
from database.repository import Repository
from utils.constants import BTN_ABOUT
from utils.helpers import esc

router = Router(name="start")

ABOUT_TEXT = (
    "ℹ️ <b>Meteora AI haqida</b>\n\n"
    "🤖 <b>Meteora AI</b> — O‘zbekiston uchun yaratilgan aqlli ob-havo yordamchisi.\n\n"
    "<b>Imkoniyatlar:</b>\n"
    "• 🌤 Hozirgi va bugungi ob-havo (ertalab/kunduz/kechki/tungi)\n"
    "• 🗓 3, 7 va 14 kunlik prognozlar\n"
    "• 🌧 Yomg‘ir va ❄️ qor prognozlari — alohida va aniq\n"
    "• ⚠️ Oldindan ogohlantirishlar (yomg‘ir, qor, aralash, muzli yog‘in, momaqaldiroq, shamol, tuman, muzlash, issiq, sovuq, harorat o‘zgarishi)\n"
    "• 🌬 Havo sifati (AQI), 🌅 quyosh chiqishi/botishi, 🌊 dengiz to‘lqinlari (qirg‘oq hududlari uchun)\n"
    "• 📰 O‘zbekcha yangiliklar va 🤖 Meteora AI suhbatdoshi\n\n"
    "<b>Ma’lumot manbalari:</b>\n"
    "Open-Meteo (ob-havo, geokodlash, havo sifati, to‘lqinlar), ishonchli RSS yangilik manbalari.\n\n"
    "<b>Eslatma:</b> barcha prognozlar taxminiy xarakterga ega va 100% kafolat bermaydi. "
    "Ogohlantirishlar faqat API signallari asosida yuboriladi; qor harorat bo‘yicha taxmin qilinmaydi.\n\n"
    "🛠 Administratorlar uchun: /admin"
)


async def build_welcome(repo: Repository, user_id: int, first_name: str | None = None) -> str:
    loc = await repo.get_user_location(user_id)
    name = esc(first_name or "do‘stim")
    lines = [
        f"Assalomu alaykum, <b>{name}</b>! 👋",
        "",
        "Men <b>Meteora AI</b> — ob-havo bo‘yicha aqlli yordamchingizman.",
        "",
    ]
    if loc:
        lines.append(f"📍 Tanlangan shahar: <b>{esc(loc['city_name'])}</b>")
    else:
        lines.append("📍 Shahar hali tanlanmagan. «📍 Shaharni tanlash» tugmasini bosing yoki shahar nomini yozing.")
    lines.extend(
        [
            "",
            "<b>Nima qila olaman?</b>",
            "• Hozirgi, bugungi va 3/7/14 kunlik prognoz",
            "• Yomg‘ir va qor ehtimoli (alohida)",
            "• Ogohlantirishlar, havo sifati, quyosh vaqtlari",
            "• Yangiliklar va Meteora AI suhbatdoshi",
            "",
            "Quyidagi menyudan bo‘limni tanlang yoki shunchaki savolingizni yozing. 🤖",
        ]
    )
    return "\n".join(lines)


async def _ensure_subscription(message: Message, data: dict[str, Any], user_id: int, is_admin: bool) -> bool:
    if is_admin:
        return True
    middleware = data.get("subscription_middleware")
    bot: Bot = data["bot"]
    if middleware is None:
        return True
    ok, pending = await middleware.check_user(bot, user_id)
    if ok:
        return True
    await middleware.send_prompt(message, pending, bot)
    return False


@router.message(CommandStart())
async def cmd_start(message: Message, state: Any, repo: Repository, **data: Any) -> None:
    await state.clear()
    user_id = message.from_user.id
    is_admin = await repo.is_admin(user_id)
    if not await _ensure_subscription(message, data, user_id, is_admin):
        return
    text = await build_welcome(repo, user_id, message.from_user.first_name)
    await safe_answer(message, text, reply_markup=main_menu_keyboard(is_admin), disable_web_page_preview=True)


@router.message(Command("help"))
async def cmd_help(message: Message, state: Any, repo: Repository, **data: Any) -> None:
    await state.clear()
    user_id = message.from_user.id
    is_admin = await repo.is_admin(user_id)
    if not await _ensure_subscription(message, data, user_id, is_admin):
        return
    await safe_answer(message, ABOUT_TEXT, reply_markup=main_menu_keyboard(is_admin), disable_web_page_preview=True)


@router.message(F.text == BTN_ABOUT)
async def about_handler(message: Message, state: Any, repo: Repository) -> None:
    await state.clear()
    is_admin = await repo.is_admin(message.from_user.id)
    await safe_answer(message, ABOUT_TEXT, reply_markup=main_menu_keyboard(is_admin), disable_web_page_preview=True)


@router.callback_query(F.data == "sub:check")
async def subscription_check_callback(callback: CallbackQuery, state: Any, repo: Repository, bot: Bot, **data: Any) -> None:
    user_id = callback.from_user.id
    middleware = data.get("subscription_middleware")
    is_admin = await repo.is_admin(user_id)
    if is_admin or middleware is None:
        await callback.answer("✅ Tekshiruv shart emas")
        text = await build_welcome(repo, user_id, callback.from_user.first_name)
        await safe_answer(callback.message, text, reply_markup=main_menu_keyboard(is_admin))
        return
    ok, pending = await middleware.check_user(bot, user_id, force=True)
    if ok:
        await callback.answer("✅ Obuna tasdiqlandi! Rahmat.")
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        text = await build_welcome(repo, user_id, callback.from_user.first_name)
        await safe_answer(callback.message, text, reply_markup=main_menu_keyboard(False), disable_web_page_preview=True)
        return
    await callback.answer("❌ Siz obuna guruhga yoki kanalga obuna bo‘lmagansiz.", show_alert=True)
    text, markup = build_subscription_prompt(pending)
    try:
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        pass


@router.callback_query(F.data == "ui:home")
async def ui_home_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    await state.clear()
    await callback.answer()
    is_admin = await repo.is_admin(callback.from_user.id)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    text = await build_welcome(repo, callback.from_user.id, callback.from_user.first_name)
    await safe_answer(callback.message, text, reply_markup=main_menu_keyboard(is_admin), disable_web_page_preview=True)


@router.callback_query(F.data == "fsm:cancel")
async def fsm_cancel_callback(callback: CallbackQuery, state: Any, repo: Repository) -> None:
    await state.clear()
    await callback.answer("Bekor qilindi")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    is_admin = await repo.is_admin(callback.from_user.id)
    await safe_answer(callback.message, "❌ Amal bekor qilindi. 🏠 Asosiy menyu", reply_markup=main_menu_keyboard(is_admin))
