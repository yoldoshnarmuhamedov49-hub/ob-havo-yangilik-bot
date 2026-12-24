"""Meteora AI — O‘zbek tilidagi aqlli ob-havo Telegram botining kirish nuqtasi.

Ishga tushish tartibi:
1. Sozlamalar (.env / muhit o‘zgaruvchilari) va logging.
2. SQLite bazasi, migratsiyalar va standart sozlamalar.
3. Xizmatlar (Open-Meteo, havo sifati, geokodlash, tarjimon, yangiliklar, AI).
4. Bot, Dispatcher, middleware va routerlar.
5. Health-check veb-serveri, o‘z-o‘zini uyg‘otish (keepalive) va scheduler.
6. Telegram long-polling; to‘xtatilganda barcha resurslar tozalanadi.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Iterable

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)
from aiohttp import web

from bot.handlers import admin as admin_handlers
from bot.handlers import ai as ai_handlers
from bot.handlers import city as city_handlers
from bot.handlers import news as news_handlers
from bot.handlers import precip as precip_handlers
from bot.handlers import settings as settings_handlers
from bot.handlers import start as start_handlers
from bot.handlers import weather as weather_handlers
from bot.middlewares.private_chat import PrivateChatMiddleware
from bot.middlewares.subscription import SubscriptionMiddleware
from bot.middlewares.throttling import ThrottlingMiddleware
from bot.middlewares.user import UserSyncMiddleware
from config import ConfigError, Settings, load_settings
from database.db import Database
from database.repository import Repository
from scheduler.jobs import SchedulerJobs
from scheduler.manager import SchedulerManager
from services.ai_service import AIService
from services.air_quality_service import AirQualityService
from services.alert_service import AlertService
from services.api_client import ApiClient
from services.geocoding_service import GeocodingService
from services.news_service import NewsService
from services.translator import Translator
from services.weather_service import WeatherService
from utils.constants import AI_DEFAULT_MAX_REQUESTS_PER_DAY, AI_DEFAULT_SYSTEM_PROMPT
from utils.logger import setup_logging
from utils.time_utils import iso_utc, now_utc

logger = logging.getLogger("meteora.main")

PUBLIC_COMMANDS: list[BotCommand] = [
    BotCommand(command="start", description="Botni ishga tushirish"),
    BotCommand(command="help", description="Yordam va bot haqida"),
]
ADMIN_COMMANDS: list[BotCommand] = [
    *PUBLIC_COMMANDS,
    BotCommand(command="admin", description="Administrator paneli"),
]

# Bot ishlash davomida health-check javobida ko‘rsatiladigan maydonlar.
KEEPALIVE_TIMEOUT_SECONDS = 20


@dataclass
class Runtime:
    """Health-check uchun zarur bo‘lgan ishlayotgan komponentlar havolalari."""

    settings: Settings
    db: Database
    manager: SchedulerManager
    started_at: Any = field(default_factory=now_utc)
    bot_username: str = ""
    bot_name: str = "Meteora AI"
    health_ok: bool = False

    async def health_payload(self) -> dict[str, Any]:
        db_ok = False
        users = 0
        try:
            await asyncio.wait_for(self.db.scalar("SELECT 1"), timeout=3)
            count = await asyncio.wait_for(self.db.scalar("SELECT COUNT(*) FROM users", default=0), timeout=3)
            users = int(count or 0)
            db_ok = True
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Health tekshiruvida DB xatosi: %s", type(exc).__name__)

        sched: dict[str, Any] = {}
        try:
            sched = self.manager.status()
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("Health tekshiruvida scheduler holati xatosi: %s", type(exc).__name__)

        started = self.started_at
        try:
            uptime = max(0, int((now_utc() - started).total_seconds())) if started else 0
        except Exception:  # pragma: no cover - himoya
            uptime = 0

        scheduler_running = bool(sched.get("running"))
        return {
            "status": "ok" if (db_ok and scheduler_running) else "degraded",
            "service": "meteora-ai",
            "bot_name": self.bot_name,
            "bot_username": self.bot_username,
            "env": self.settings.env,
            "db_ok": db_ok,
            "users": users,
            "uptime_seconds": uptime,
            "scheduler_running": scheduler_running,
            "jobs_count": int(sched.get("jobs_count") or 0),
            "city_groups": int(sched.get("city_groups") or 0),
            "last_monitor_at": sched.get("last_monitor_at"),
            "last_news_at": sched.get("last_news_at"),
            "last_report_at": sched.get("last_report_at"),
            "monitor_interval_minutes": sched.get("monitor_interval_minutes"),
            "next_run_times": sched.get("next_run_times") or {},
            "time": iso_utc(),
        }


# ---------------------------------------------------------------------------
# Health-check veb-serveri
# ---------------------------------------------------------------------------
def build_health_app(runtime: Runtime) -> web.Application:
    """`/` va `/health` manzillariga javob beruvchi kichik aiohttp ilovasi."""

    app = web.Application()

    async def handle_health(_request: web.Request) -> web.Response:
        try:
            payload = await asyncio.wait_for(runtime.health_payload(), timeout=5)
        except Exception as exc:  # pragma: no cover - himoya
            payload = {
                "status": "degraded",
                "service": "meteora-ai",
                "error": type(exc).__name__,
                "time": iso_utc(),
            }
        # Render health-check uchun 2xx qaytarish muhim; holat `status` maydonida ko‘rinadi.
        return web.json_response(payload, status=200)

    app.router.add_get("/", handle_health)
    app.router.add_get("/health", handle_health)
    return app


async def start_health_server(runtime: Runtime) -> web.AppRunner | None:
    """Health-check serverini ishga tushiradi. Port band bo‘lsa bot ishlashda davom etadi."""
    runner = web.AppRunner(build_health_app(runtime), access_log=None)
    await runner.setup()
    try:
        site = web.TCPSite(runner, host=runtime.settings.web_host, port=runtime.settings.port)
        await site.start()
    except OSError as exc:
        logger.error(
            "Health serverini %s:%s portida ochib bo‘lmadi (%s); bot davom etadi",
            runtime.settings.web_host,
            runtime.settings.port,
            type(exc).__name__,
        )
        with suppress(Exception):
            await runner.cleanup()
        return None
    runtime.health_ok = True
    logger.info("Health server %s:%s manzilida ishga tushdi", runtime.settings.web_host, runtime.settings.port)
    return runner


# ---------------------------------------------------------------------------
# O‘z-o‘zini uyg‘otish (Render bepul tarifi uxlab qolishiga qarshi)
# ---------------------------------------------------------------------------
def keepalive_url(settings: Settings, health_started: bool) -> str | None:
    """Keepalive uchun manzilni tanlaydi: tashqi Render URL yoki mahalliy health server."""
    if settings.render_external_url:
        return f"{settings.render_external_url}/health"
    if health_started:
        host = settings.web_host
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        return f"http://{host}:{settings.port}/health"
    return None


async def keepalive_loop(url: str, interval_seconds: int, stop_event: asyncio.Event) -> None:
    """Har `interval_seconds` soniyada `/health` manzilini chaqirib turadi (faqat log)."""
    interval = max(60, int(interval_seconds))
    timeout = aiohttp.ClientTimeout(total=KEEPALIVE_TIMEOUT_SECONDS)
    logger.info("Keepalive yoqildi: har %s soniyada %s", interval, url)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                raise
            try:
                async with session.get(url) as response:
                    status = response.status
                if 200 <= status < 300:
                    logger.debug("Keepalive muvaffaqiyatli: HTTP %s", status)
                else:
                    logger.warning("Keepalive javobi kutilmagan: HTTP %s", status)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Keepalive so‘rovida xato: %s", type(exc).__name__)


# ---------------------------------------------------------------------------
# Bot buyruqlari
# ---------------------------------------------------------------------------
async def set_bot_commands(bot: Bot, admin_ids: Iterable[int] = ()) -> None:
    """Shaxsiy chatlar va adminlar uchun bot menyusidagi buyruqlarni o‘rnatadi.

    Guruh va kanallarda buyruqlar menyusi ko‘rinmasligi uchun eski umumiy
    (default) ro‘yxat tozalanadi va buyruqlar faqat shaxsiy chatlarga qo‘yiladi.
    """
    try:
        await bot.delete_my_commands(scope=BotCommandScopeDefault())
    except TelegramAPIError as exc:
        logger.warning("Umumiy bot buyruqlarini tozalab bo‘lmadi: %s", type(exc).__name__)
    try:
        await bot.set_my_commands(PUBLIC_COMMANDS, scope=BotCommandScopeAllPrivateChats())
    except TelegramAPIError as exc:
        logger.warning("Shaxsiy chat buyruqlarini o‘rnatib bo‘lmadi: %s", type(exc).__name__)
    for admin_id in admin_ids:
        try:
            await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=int(admin_id)))
        except TelegramAPIError:
            # Admin hali botni /start qilmagan bo‘lishi mumkin — bu normal holat.
            continue


async def initial_news_fetch(news_service: NewsService) -> None:
    """Ishga tushganda yangiliklar bazasini oldindan to‘ldiradi (xabar yubormaydi)."""
    try:
        result = await news_service.fetch_all(deliver=False)
        logger.info(
            "Boshlang‘ich yangiliklar yuklandi: manba=%s yangi=%s tarjima=%s xato=%s",
            result.get("sources", 0), result.get("new", 0),
            result.get("translated", 0), len(result.get("errors") or []),
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Boshlang‘ich yangiliklar yuklashda xato: %s", type(exc).__name__)


# ---------------------------------------------------------------------------
# Asosiy oqim
# ---------------------------------------------------------------------------
async def run() -> None:
    # 1. Sozlamalar va logging
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"❌ Sozlamalar xatosi: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    settings.ensure_dirs()
    setup_logging(settings.log_level, settings.log_dir, secrets=settings.secret_values())
    logger.info("Meteora AI ishga tushmoqda (muhit: %s)", settings.env)

    # 2. Ma’lumotlar bazasi
    db = Database(settings.db_path, settings.backup_dir)
    await db.initialize()
    repo = Repository(db)
    await repo.seed_defaults(
        settings.admin_ids,
        ai_defaults={
            "provider": settings.ai_provider,
            "base_url": settings.ai_base_url,
            "model": settings.ai_model,
            "system_prompt": AI_DEFAULT_SYSTEM_PROMPT,
            "max_requests_per_day": AI_DEFAULT_MAX_REQUESTS_PER_DAY,
        },
    )

    # 3. Bot va xizmatlar
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    api = ApiClient(settings, repo)
    weather_service = WeatherService(settings, api)
    air_service = AirQualityService(settings, api)
    geocoding_service = GeocodingService(settings, api)
    translator = Translator(settings, api, repo)
    alert_service = AlertService(bot, repo)
    news_service = NewsService(settings, repo, api, translator, alert_service)
    ai_service = AIService(settings, repo, api, weather_service, air_service)

    jobs = SchedulerJobs(settings, repo, db, weather_service, air_service, alert_service, news_service)
    manager = SchedulerManager(jobs, repo, settings)

    # 4. Dispatcher, middleware va routerlar
    dp = Dispatcher()
    subscription_middleware = SubscriptionMiddleware(repo)
    started_at = now_utc()

    dp["repo"] = repo
    dp["db"] = db
    dp["settings"] = settings
    dp["bot"] = bot
    dp["api_client"] = api
    dp["weather_service"] = weather_service
    dp["air_service"] = air_service
    dp["geocoding_service"] = geocoding_service
    dp["translator"] = translator
    dp["alert_service"] = alert_service
    dp["news_service"] = news_service
    dp["ai_service"] = ai_service
    dp["scheduler_manager"] = manager
    dp["started_at"] = started_at
    dp["subscription_middleware"] = subscription_middleware

    private_only = PrivateChatMiddleware()
    throttling = ThrottlingMiddleware()
    user_sync = UserSyncMiddleware()
    for observer in (dp.message, dp.callback_query, dp.edited_message):
        observer.outer_middleware(private_only)
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(throttling)
        observer.outer_middleware(user_sync)
        observer.outer_middleware(subscription_middleware)

    dp.include_routers(
        start_handlers.router,
        city_handlers.router,
        weather_handlers.router,
        precip_handlers.router,
        news_handlers.router,
        settings_handlers.router,
        admin_handlers.router,
        ai_handlers.router,
    )

    runtime = Runtime(settings=settings, db=db, manager=manager, started_at=started_at)

    runner: web.AppRunner | None = None
    stop_event = asyncio.Event()
    keepalive_task: asyncio.Task[Any] | None = None
    news_task: asyncio.Task[Any] | None = None
    polling_started = False

    try:
        # 5. Bot identifikatsiyasi va buyruqlar
        me = await bot.get_me()
        runtime.bot_username = f"@{me.username}" if me.username else ""
        runtime.bot_name = me.full_name or me.first_name or "Meteora AI"
        logger.info("Bot tasdiqlandi: %s (id=%s)", runtime.bot_username or runtime.bot_name, me.id)
        await set_bot_commands(bot, settings.admin_ids)

        # 6. Health server, keepalive, scheduler
        runner = await start_health_server(runtime)

        url = keepalive_url(settings, runner is not None)
        if settings.keepalive_enabled and url:
            keepalive_task = asyncio.create_task(
                keepalive_loop(url, settings.keepalive_interval_seconds, stop_event),
                name="meteora-keepalive",
            )
        elif settings.keepalive_enabled:
            logger.info("Keepalive o‘chirildi: health server ham, tashqi URL ham mavjud emas")

        await manager.start()
        news_task = asyncio.create_task(initial_news_fetch(news_service), name="meteora-initial-news")

        # 7. Long-polling
        polling_started = True
        logger.info("Telegram long-polling boshlandi")
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            handle_signals=True,
        )
        logger.info("Polling to‘xtadi")
    finally:
        # 8. Tozalash (qat’iy tartibda, har biri himoyalangan)
        stop_event.set()
        if keepalive_task is not None:
            keepalive_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await keepalive_task
        if news_task is not None and not news_task.done():
            news_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await news_task
        if polling_started:
            # Bot sessiyasi yopilishidan oldin polling to‘liq to‘xtagan bo‘lishi kerak.
            with suppress(Exception):
                await dp.stop_polling()
        manager.shutdown()
        if runner is not None:
            with suppress(Exception):
                await runner.cleanup()
        with suppress(Exception):
            await api.close()
        with suppress(Exception):
            await bot.session.close()
        with suppress(Exception):
            await db.close()
        logger.info("Meteora AI to‘liq to‘xtatildi")


def main() -> None:
    """Sinxron kirish nuqtasi."""
    try:
        asyncio.run(run())
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
