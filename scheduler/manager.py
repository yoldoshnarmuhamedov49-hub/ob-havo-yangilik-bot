"""APScheduler asosidagi vazifalar menejeri: monitoring, hisobotlar, yangiliklar, tozalash."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import Settings
from database.repository import Repository
from scheduler.jobs import SchedulerJobs
from utils.time_utils import iso_utc, now_utc

logger = logging.getLogger(__name__)


class SchedulerManager:
    """Scheduler hayotiy sikli, jadvalni qayta sozlash va holat haqida ma’lumot."""

    def __init__(self, jobs: SchedulerJobs, repo: Repository, settings: Settings) -> None:
        self.jobs = jobs
        self.repo = repo
        self.settings = settings
        self.scheduler: AsyncIOScheduler | None = None
        self.started_at: datetime | None = None
        self.last_monitor_at: datetime | None = None
        self.last_news_at: datetime | None = None
        self.last_report_at: datetime | None = None
        self.last_cleanup_at: datetime | None = None
        self.last_city_groups: int = 0
        self.last_monitor_error: str | None = None
        self.last_news_result: dict[str, Any] | None = None
        self._monitor_interval: int = 30

    # ------------------------------------------------------------------
    # Ishga tushirish / to‘xtatish
    # ------------------------------------------------------------------
    async def start(self) -> None:
        if self.scheduler is not None and self.scheduler.running:
            return
        bot_settings = await self.repo.get_bot_settings()
        interval = max(1, int(bot_settings.get("monitor_interval_minutes") or 30))
        self._monitor_interval = interval

        scheduler = AsyncIOScheduler(
            timezone=timezone.utc,
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 120},
        )
        # Scheduler ishga tushgandan keyin vazifalarni qo‘shamiz (event loop mavjud bo‘lishi kerak).
        scheduler.start()
        self.scheduler = scheduler
        self.started_at = now_utc()
        now = now_utc()

        scheduler.add_job(
            self._run_monitor_job,
            IntervalTrigger(minutes=interval, timezone=timezone.utc),
            id="monitor",
            name="Ob-havo monitoringi",
            next_run_time=now + timedelta(seconds=15),
            replace_existing=True,
        )
        scheduler.add_job(
            self._run_reports_job,
            IntervalTrigger(minutes=1, timezone=timezone.utc),
            id="reports",
            name="Kunlik va kechki hisobotlar",
            next_run_time=now + timedelta(seconds=20),
            replace_existing=True,
        )
        scheduler.add_job(
            self._run_news_job,
            IntervalTrigger(minutes=30, timezone=timezone.utc),
            id="news",
            name="Yangiliklar",
            next_run_time=now + timedelta(seconds=60),
            replace_existing=True,
        )
        scheduler.add_job(
            self._run_cleanup_job,
            CronTrigger(hour=3, minute=15, timezone=timezone.utc),
            id="cleanup",
            name="Kesh tozalash va zaxira nusxa",
            replace_existing=True,
        )
        logger.info("Scheduler ishga tushdi: monitoring har %s daqiqada", interval)

    def shutdown(self) -> None:
        scheduler = self.scheduler
        self.scheduler = None
        if scheduler is not None:
            try:
                if scheduler.running:
                    scheduler.shutdown(wait=False)
            except Exception as exc:  # pragma: no cover - himoya
                logger.warning("Schedulerni to‘xtatishda xato: %s", type(exc).__name__)

    def reschedule_monitor(self, interval_minutes: int | None = None) -> bool:
        """Monitoring oralig‘ini o‘zgartirib, jadvalni qayta rejalashtiradi.

        Qaytaradi: jadval haqiqatan ham o‘zgartirilgan bo‘lsa True.
        """
        try:
            new_interval = int(interval_minutes if interval_minutes is not None else self._monitor_interval)
        except (TypeError, ValueError):
            return False
        new_interval = max(1, new_interval)
        scheduler = self.scheduler
        if scheduler is None or not scheduler.running:
            return False
        if new_interval == self._monitor_interval:
            return False
        scheduler.add_job(
            self._run_monitor_job,
            IntervalTrigger(minutes=new_interval, timezone=timezone.utc),
            id="monitor",
            name="Ob-havo monitoringi",
            next_run_time=now_utc() + timedelta(seconds=5),
            replace_existing=True,
        )
        self._monitor_interval = new_interval
        logger.info("Monitoring oralig‘i o‘zgartirildi: har %s daqiqada", new_interval)
        return True

    # ------------------------------------------------------------------
    # Vazifalar (xatolar yutiladi, scheduler yiqilmaydi)
    # ------------------------------------------------------------------
    async def _run_monitor_job(self) -> None:
        self.last_monitor_at = now_utc()
        try:
            summary = await self.jobs.run_monitor()
            self.last_city_groups = int(summary.get("groups") or 0)
            self.last_monitor_error = None
            logger.info(
                "Monitoring yakunlandi: guruh=%s hodisa=%s ogohlantirish=%s xavf=%s havo=%s o‘tkazildi=%s xato=%s",
                summary.get("groups", 0), summary.get("events", 0), summary.get("alerts", 0),
                summary.get("hazards", 0), summary.get("air", 0), summary.get("skipped", 0),
                summary.get("failed", 0),
            )
        except Exception as exc:
            self.last_monitor_error = type(exc).__name__
            logger.error("Monitoring vazifasida kutilmagan xato: %s", type(exc).__name__)

    async def _run_reports_job(self) -> None:
        try:
            summary = await self.jobs.send_due_reports()
            self.last_report_at = now_utc()
            if any(summary.get(key, 0) for key in ("daily", "evening", "failed")):
                logger.info(
                    "Hisobotlar: kunlik=%s kechki=%s band=%s xato=%s",
                    summary.get("daily", 0), summary.get("evening", 0),
                    summary.get("claimed", 0), summary.get("failed", 0),
                )
        except Exception as exc:
            logger.error("Hisobotlar vazifasida kutilmagan xato: %s", type(exc).__name__)

    async def _run_news_job(self) -> None:
        try:
            result = await self.jobs.run_news(deliver=True)
            self.last_news_result = dict(result)
            self.last_news_at = now_utc()
            logger.info(
                "Yangiliklar yangilandi: manba=%s yangi=%s tarjima=%s yetkazildi=%s xatolar=%s",
                result.get("sources", 0), result.get("new", 0), result.get("translated", 0),
                result.get("delivered", 0), len(result.get("errors") or []),
            )
        except Exception as exc:
            logger.error("Yangiliklar vazifasida kutilmagan xato: %s", type(exc).__name__)

    async def _run_cleanup_job(self) -> None:
        try:
            result = await self.jobs.run_cleanup()
            self.last_cleanup_at = now_utc()
            logger.info(
                "Kunlik tozalash: kesh=%s zaxira=%s eski_zaxira_o‘chirildi=%s",
                result.get("cache_purged", 0), result.get("backup"), result.get("pruned", 0),
            )
        except Exception as exc:
            logger.error("Tozalash vazifasida kutilmagan xato: %s", type(exc).__name__)

    # ------------------------------------------------------------------
    # Holat
    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        scheduler = self.scheduler
        running = bool(scheduler is not None and scheduler.running)
        jobs_count = 0
        next_run_times: dict[str, str] = {}
        next_run_labels: dict[str, str] = {}
        if scheduler is not None:
            try:
                jobs = list(scheduler.get_jobs())
                jobs_count = len(jobs)
                for job in jobs:
                    next_run = getattr(job, "next_run_time", None)
                    if next_run is not None:
                        label = str(job.name or job.id)
                        next_run_times[label] = iso_utc(next_run)
                        next_run_labels[label] = next_run.strftime("%H:%M")
            except Exception:  # pragma: no cover - himoya
                pass
        return {
            "running": running,
            "jobs_count": jobs_count,
            "city_groups": self.last_city_groups,
            "monitor_interval_minutes": self._monitor_interval,
            "last_monitor_at": iso_utc(self.last_monitor_at) if self.last_monitor_at else None,
            "last_news_at": iso_utc(self.last_news_at) if self.last_news_at else None,
            "last_report_at": iso_utc(self.last_report_at) if self.last_report_at else None,
            "last_cleanup_at": iso_utc(self.last_cleanup_at) if self.last_cleanup_at else None,
            "last_monitor_error": self.last_monitor_error,
            "next_run_times": next_run_times,
        }
