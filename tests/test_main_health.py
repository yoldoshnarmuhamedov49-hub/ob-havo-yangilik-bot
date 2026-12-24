"""Asosiy health-check, keepalive va bot buyruqlari testlari."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from aiogram import Bot
from aiogram.types import (
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)

from config import Settings
from database.db import Database
from database.repository import Repository
from main import (
    ADMIN_COMMANDS,
    PUBLIC_COMMANDS,
    Runtime,
    build_health_app,
    initial_news_fetch,
    keepalive_url,
    set_bot_commands,
)
from scheduler.jobs import SchedulerJobs
from scheduler.manager import SchedulerManager

OWNER_ID = 111


@pytest.fixture
def settings(tmp_path):
    return Settings(
        bot_token="123456789:AAH_test_token_abcdefghij",
        admin_ids=(OWNER_ID,),
        data_dir=tmp_path / "data",
        env="test",
        log_level="WARNING",
        keepalive_enabled=True,
        keepalive_interval_seconds=300,
        request_timeout_seconds=20,
        default_timezone="Asia/Tashkent",
    )


@pytest.fixture
async def local_db(settings):
    settings.ensure_dirs()
    database = Database(settings.db_path, settings.backup_dir)
    await database.initialize()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def local_repo(local_db):
    repository = Repository(local_db)
    await repository.seed_defaults((OWNER_ID,))
    return repository


@pytest.fixture
def mock_manager():
    mgr = MagicMock(spec=SchedulerManager)
    mgr.status.return_value = {
        "running": True,
        "jobs_count": 4,
        "city_groups": 1,
        "monitor_interval_minutes": 30,
        "last_monitor_at": None,
        "last_news_at": None,
        "last_report_at": None,
        "last_cleanup_at": None,
        "last_monitor_error": None,
        "next_run_times": {},
    }
    return mgr


class TestRuntimeHealthPayload:
    async def test_health_payload_ok_when_db_and_scheduler_running(self, local_db, local_repo, mock_manager, settings):
        runtime = Runtime(
            settings=settings,
            db=local_db,
            manager=mock_manager,
            started_at=datetime.now(timezone.utc),
            bot_username="@test_bot",
            bot_name="Meteora AI",
        )
        payload = await runtime.health_payload()
        assert payload["status"] == "ok"
        assert payload["service"] == "meteora-ai"
        assert payload["bot_name"] == "Meteora AI"
        assert payload["bot_username"] == "@test_bot"
        assert payload["db_ok"] is True
        assert payload["scheduler_running"] is True
        assert payload["users"] >= 0
        assert payload["uptime_seconds"] >= 0
        assert payload["jobs_count"] == 4
        assert payload["city_groups"] == 1
        assert "time" in payload

    async def test_health_payload_degraded_when_db_fails(self, mock_manager, settings):
        bad_db = MagicMock(spec=Database)
        bad_db.scalar = AsyncMock(side_effect=RuntimeError("db down"))
        runtime = Runtime(settings=settings, db=bad_db, manager=mock_manager, started_at=None)
        payload = await runtime.health_payload()
        assert payload["status"] == "degraded"
        assert payload["db_ok"] is False
        assert payload["users"] == 0

    async def test_health_payload_degraded_when_scheduler_stops(self, local_db, local_repo, mock_manager, settings):
        mock_manager.status.return_value = {
            "running": False,
            "jobs_count": 0,
            "city_groups": 0,
            "monitor_interval_minutes": 30,
            "last_monitor_at": None,
            "last_news_at": None,
            "last_report_at": None,
            "last_cleanup_at": None,
            "last_monitor_error": None,
            "next_run_times": {},
        }
        runtime = Runtime(settings=settings, db=local_db, manager=mock_manager, started_at=None)
        payload = await runtime.health_payload()
        assert payload["status"] == "degraded"
        assert payload["scheduler_running"] is False


class TestBuildHealthApp:
    async def test_get_health_200_json(self, local_db, local_repo, mock_manager, settings):
        runtime = Runtime(
            settings=settings,
            db=local_db,
            manager=mock_manager,
            started_at=datetime.now(timezone.utc),
            bot_username="@test_bot",
            bot_name="Meteora AI",
        )
        app = build_health_app(runtime)
        async with TestServer(app) as server:
            async with TestClient(server) as client:
                resp = await client.get("/health")
                assert resp.status == 200
                data = await resp.json()
                assert data["status"] == "ok"
                assert data["service"] == "meteora-ai"
                assert data["db_ok"] is True

    async def test_get_root_also_200(self, local_db, local_repo, mock_manager, settings):
        runtime = Runtime(
            settings=settings,
            db=local_db,
            manager=mock_manager,
            started_at=datetime.now(timezone.utc),
        )
        app = build_health_app(runtime)
        async with TestServer(app) as server:
            async with TestClient(server) as client:
                resp = await client.get("/")
                assert resp.status == 200
                data = await resp.json()
                assert data["service"] == "meteora-ai"


class TestKeepaliveUrl:
    def test_keepalive_with_render_external_url(self, settings):
        settings.render_external_url = "https://my-render-url.onrender.com"
        assert keepalive_url(settings, True) == "https://my-render-url.onrender.com/health"

    def test_keepalive_without_render_url_but_health_started(self, settings):
        settings.render_external_url = ""
        settings.web_host = "0.0.0.0"
        settings.port = 8080
        assert keepalive_url(settings, True) == "http://127.0.0.1:8080/health"

    def test_keepalive_no_url_no_server(self, settings):
        settings.render_external_url = ""
        assert keepalive_url(settings, False) is None


class TestSetBotCommands:
    async def test_set_bot_commands_public_and_admin(self):
        bot = MagicMock(spec=Bot)
        bot.set_my_commands = AsyncMock()
        bot.delete_my_commands = AsyncMock()
        await set_bot_commands(bot, (OWNER_ID,))
        bot.delete_my_commands.assert_awaited_once_with(scope=BotCommandScopeDefault())
        bot.set_my_commands.assert_any_call(PUBLIC_COMMANDS, scope=BotCommandScopeAllPrivateChats())
        bot.set_my_commands.assert_any_call(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=OWNER_ID))

    async def test_set_bot_commands_public_only(self):
        bot = MagicMock(spec=Bot)
        bot.set_my_commands = AsyncMock()
        bot.delete_my_commands = AsyncMock()
        await set_bot_commands(bot, ())
        bot.delete_my_commands.assert_awaited_once_with(scope=BotCommandScopeDefault())
        bot.set_my_commands.assert_called_once_with(PUBLIC_COMMANDS, scope=BotCommandScopeAllPrivateChats())


class TestInitialNewsFetch:
    async def test_initial_news_fetch_deliver_false(self, caplog):
        news_svc = MagicMock()
        news_svc.fetch_all = AsyncMock(
            return_value={"sources": 5, "new": 3, "translated": 1, "delivered": 0, "errors": []}
        )
        with caplog.at_level("INFO"):
            await initial_news_fetch(news_svc)
        news_svc.fetch_all.assert_called_once_with(deliver=False)
        assert "Boshlang‘ich yangiliklar yuklandi" in caplog.text


class TestSchedulerManagerLifecycle:
    async def test_manager_start_status_and_shutdown(self, local_db, local_repo, settings):
        jobs = SchedulerJobs(
            settings, local_repo, local_db, MagicMock(), MagicMock(), MagicMock(), MagicMock()
        )
        manager = SchedulerManager(jobs, local_repo, settings)
        await manager.start()
        try:
            status = manager.status()
            assert status["running"] is True
            assert status["jobs_count"] == 4
            for key in (
                "running",
                "jobs_count",
                "city_groups",
                "monitor_interval_minutes",
                "last_monitor_at",
                "last_news_at",
                "last_report_at",
                "last_cleanup_at",
                "last_monitor_error",
                "next_run_times",
            ):
                assert key in status
        finally:
            manager.shutdown()
