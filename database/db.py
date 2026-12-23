"""SQLite (aiosqlite) ulanishi, migratsiyalar, kesh va zaxira nusxalar."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Iterable, Sequence

import aiosqlite

from utils.time_utils import iso_utc, now_utc, parse_utc

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
REQUIRED_TABLES = (
    "users", "user_settings", "user_locations", "subscriptions", "weather_cache",
    "weather_alerts", "precipitation_events", "daily_reports", "evening_reports",
    "news_sources", "news_items", "admins", "admin_roles", "admin_logs", "broadcasts",
    "api_logs", "bot_settings", "ai_settings",
)


def _row_to_dict(row: aiosqlite.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    """Asinxron SQLite ma'lumotlar bazasi bilan ishlash qatlami."""

    def __init__(self, path: str | Path, backup_dir: str | Path | None = None) -> None:
        self.path = Path(path)
        self.backup_dir = Path(backup_dir) if backup_dir else self.path.parent / "backups"
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Ulanish va migratsiyalar
    # ------------------------------------------------------------------
    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Ma’lumotlar bazasi ulanmagan. Avval connect() chaqiring.")
        return self._conn

    @property
    def is_connected(self) -> bool:
        return self._conn is not None

    async def connect(self) -> None:
        async with self._connect_lock:
            if self._conn is not None:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            conn = await aiosqlite.connect(str(self.path), timeout=30.0)
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute("PRAGMA busy_timeout = 10000")
            try:
                await conn.execute("PRAGMA journal_mode = WAL")
                await conn.execute("PRAGMA synchronous = NORMAL")
            except sqlite3.DatabaseError:
                logger.warning("WAL rejimini yoqib bo‘lmadi, standart rejim ishlatiladi")
            await conn.commit()
            self._conn = conn

    async def close(self) -> None:
        async with self._connect_lock:
            if self._conn is not None:
                try:
                    await self._conn.commit()
                    await self._conn.close()
                finally:
                    self._conn = None

    async def initialize(self) -> None:
        """Migratsiyalarni qo‘llaydi va jadval mavjudligini tekshiradi."""
        if self._conn is None:
            await self.connect()
        await self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        await self.conn.commit()
        migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        for migration in migration_files:
            version = migration.name
            row = await self.fetchone("SELECT version FROM schema_migrations WHERE version = ?", (version,))
            if row:
                continue
            script = migration.read_text(encoding="utf-8")
            await self.conn.executescript(script)
            await self.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (version, iso_utc()),
            )
            await self.conn.commit()
            logger.info("Migratsiya qo‘llandi: %s", version)
        await self._ensure_columns()
        await self.verify_schema()

    async def _ensure_columns(self) -> None:
        """Eski bazalarga yangi ustunlarni xavfsiz qo‘shadi."""
        additions = {
            "user_settings": {"air_quality_alerts": "INTEGER NOT NULL DEFAULT 1"},
            "daily_reports": {"attempts": "INTEGER NOT NULL DEFAULT 0", "last_attempt_at": "TEXT"},
            "evening_reports": {"attempts": "INTEGER NOT NULL DEFAULT 0", "last_attempt_at": "TEXT"},
        }
        for table, cols in additions.items():
            existing = {row["name"] for row in await self.fetchall(f"PRAGMA table_info({table})")}
            for col, definition in cols.items():
                if col not in existing:
                    await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")
        await self.conn.commit()

    async def verify_schema(self) -> None:
        rows = await self.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'")
        names = {row["name"] for row in rows}
        missing = [t for t in REQUIRED_TABLES if t not in names]
        if missing:
            raise RuntimeError(f"Ma’lumotlar bazasida jadvallar yetishmaydi: {', '.join(missing)}")

    # ------------------------------------------------------------------
    # Past darajadagi so‘rovlar
    # ------------------------------------------------------------------
    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        async with self._lock:
            cursor = await self.conn.execute(sql, tuple(params))
            await self.conn.commit()
            return cursor.lastrowid

    async def executemany(self, sql: str, params_seq: Iterable[Sequence[Any]]) -> None:
        async with self._lock:
            await self.conn.executemany(sql, [tuple(p) for p in params_seq])
            await self.conn.commit()

    async def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        cursor = await self.conn.execute(sql, tuple(params))
        row = await cursor.fetchone()
        await cursor.close()
        return _row_to_dict(row)

    async def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(sql, tuple(params))
        rows = await cursor.fetchall()
        await cursor.close()
        return [dict(row) for row in rows]

    async def scalar(self, sql: str, params: Sequence[Any] = (), default: Any = None) -> Any:
        cursor = await self.conn.execute(sql, tuple(params))
        row = await cursor.fetchone()
        await cursor.close()
        if row is None:
            return default
        value = row[0]
        return default if value is None else value

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Bir nechta so‘rovni atomar bajarish uchun tranzaksiya."""
        async with self._lock:
            try:
                yield self.conn
                await self.conn.commit()
            except Exception:
                await self.conn.rollback()
                raise

    # ------------------------------------------------------------------
    # Kesh
    # ------------------------------------------------------------------
    async def cache_get(self, key: str, allow_stale: bool = False) -> tuple[Any | None, bool, str | None]:
        """(ma'lumot, eskirganmi, olingan_vaqt) qaytaradi."""
        row = await self.fetchone("SELECT payload, expires_at, created_at FROM weather_cache WHERE cache_key = ?", (key,))
        if not row:
            return None, False, None
        expires = parse_utc(row["expires_at"])
        stale = bool(expires and expires <= now_utc())
        if stale and not allow_stale:
            return None, True, row["created_at"]
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            return None, True, None
        return payload, stale, row["created_at"]

    async def cache_set(self, key: str, payload: Any, ttl_seconds: int) -> None:
        now = now_utc()
        expires = now + timedelta(seconds=max(1, int(ttl_seconds)))
        await self.execute(
            """
            INSERT INTO weather_cache(cache_key, payload, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload = excluded.payload,
                expires_at = excluded.expires_at,
                created_at = excluded.created_at
            """,
            (key, json.dumps(payload, ensure_ascii=False, separators=(",", ":")), iso_utc(expires), iso_utc(now)),
        )

    async def cache_clear(self, prefix: str | None = None) -> int:
        if prefix:
            rows = await self.fetchall("SELECT cache_key FROM weather_cache WHERE cache_key LIKE ?", (prefix + "%",))
            for row in rows:
                await self.execute("DELETE FROM weather_cache WHERE cache_key = ?", (row["cache_key"],))
            return len(rows)
        count = int(await self.scalar("SELECT COUNT(*) FROM weather_cache", default=0))
        await self.execute("DELETE FROM weather_cache")
        return count

    async def cache_purge_expired(self, keep_stale_hours: int = 24) -> int:
        cutoff = iso_utc(now_utc() - timedelta(hours=keep_stale_hours))
        async with self._lock:
            cursor = await self.conn.execute("DELETE FROM weather_cache WHERE expires_at < ?", (cutoff,))
            await self.conn.commit()
            return int(cursor.rowcount or 0)

    # ------------------------------------------------------------------
    # Zaxira nusxalar
    # ------------------------------------------------------------------
    async def backup(self, prefix: str = "meteora") -> Path:
        """SQLite online backup API orqali izchil zaxira nusxa yaratadi."""
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        safe_prefix = "".join(ch for ch in prefix if ch.isalnum() or ch in ("-", "_")) or "meteora"
        target = self.backup_dir / f"{safe_prefix}_{stamp}.sqlite"
        dest = await aiosqlite.connect(str(target))
        try:
            await self.conn.backup(dest)
            await dest.commit()
        finally:
            await dest.close()
        logger.info("Zaxira nusxa yaratildi: %s", target.name)
        return target

    def list_backups(self) -> list[dict[str, Any]]:
        if not self.backup_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(self.backup_dir.glob("*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True):
            stat = path.stat()
            items.append({
                "name": path.name,
                "path": path,
                "size": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
            })
        return items

    def _safe_backup_path(self, name: str) -> Path:
        if not name or Path(name).name != name or not name.endswith(".sqlite"):
            raise ValueError("Zaxira nusxa nomi noto‘g‘ri.")
        path = (self.backup_dir / name).resolve()
        root = self.backup_dir.resolve()
        if path.parent != root:
            raise ValueError("Zaxira nusxasi papkadan tashqarida bo‘lishi mumkin emas.")
        if not path.exists():
            raise FileNotFoundError("Zaxira nusxasi topilmadi.")
        return path

    async def delete_backup(self, name: str) -> None:
        path = self._safe_backup_path(name)
        path.unlink()
        logger.info("Zaxira nusxa o‘chirildi: %s", name)

    async def restore_backup(self, name: str) -> Path:
        """Tekshirilgan zaxira nusxadan bazani tiklaydi."""
        path = self._safe_backup_path(name)
        source = await aiosqlite.connect(str(path))
        try:
            cursor = await source.execute("PRAGMA integrity_check")
            row = await cursor.fetchone()
            await cursor.close()
            if not row or str(row[0]).lower() != "ok":
                raise ValueError("Zaxira nusxasi buzilgan (integrity_check muvaffaqiyatsiz).")
            cursor = await source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
            has_users = await cursor.fetchone()
            await cursor.close()
            if not has_users:
                raise ValueError("Bu fayl Meteora AI zaxira nusxasiga o‘xshamaydi.")
            await source.backup(self.conn)
            await self.conn.commit()
        finally:
            await source.close()
        await self.initialize()
        logger.info("Baza zaxira nusxasidan tiklandi: %s", name)
        return path

    # ------------------------------------------------------------------
    # Statistika
    # ------------------------------------------------------------------
    async def integrity_check(self) -> bool:
        try:
            cursor = await self.conn.execute("PRAGMA quick_check")
            row = await cursor.fetchone()
            await cursor.close()
            return bool(row and str(row[0]).lower() == "ok")
        except Exception:
            return False

    async def table_counts(self, tables: Sequence[str] | None = None) -> dict[str, int]:
        tables = tables or REQUIRED_TABLES
        counts: dict[str, int] = {}
        for table in tables:
            try:
                counts[table] = int(await self.scalar(f"SELECT COUNT(*) FROM {table}", default=0))
            except Exception:
                counts[table] = -1
        return counts

    def file_size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    async def database_info(self) -> dict[str, Any]:
        counts = await self.table_counts(REQUIRED_TABLES + ("required_channels", "precipitation_alert_log", "news_deliveries"))
        backups = self.list_backups()
        backup_size = sum(b["size"] for b in backups)
        return {
            "path": str(self.path),
            "size_bytes": self.file_size(),
            "backup_count": len(backups),
            "backup_size_bytes": backup_size,
            "counts": counts,
            "integrity": await self.integrity_check(),
        }
