"""Asinxron HTTP mijoz: kesh, qayta urinish, so‘rovlarni birlashtirish va API loglari."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any

import aiohttp

from config import Settings
from database.repository import Repository
from utils.time_utils import iso_utc

logger = logging.getLogger(__name__)


class ApiError(RuntimeError):
    """Tashqi API xatosi."""

    def __init__(self, message: str, service: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.service = service
        self.status = status


def _normalize_params(params: dict[str, Any] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in (params or {}).items():
        if value is None:
            continue
        if isinstance(value, bool):
            result[str(key)] = "true" if value else "false"
        elif isinstance(value, (list, tuple)):
            result[str(key)] = ",".join(str(v) for v in value)
        else:
            result[str(key)] = str(value)
    return result


def _make_cache_key(service: str, url: str, params: dict[str, str], body: Any = None) -> str:
    raw = json.dumps({"s": service, "u": url, "p": params, "b": body}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ApiClient:
    """Barcha tashqi API so‘rovlari uchun yagona xavfsiz mijoz."""

    def __init__(self, settings: Settings, repo: Repository) -> None:
        self.settings = settings
        self.repo = repo
        self._session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self._inflight: dict[str, asyncio.Task[Any]] = {}
        self._inflight_lock = asyncio.Lock()
        self._default_headers = {
            "User-Agent": "MeteoraAI/1.0 (+https://github.com/yoldoshnarmuhamedov49-hub/ob-havo-yangilik-bot)"
        }

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is not None and not self._session.closed:
            return self._session
        async with self._session_lock:
            if self._session is None or self._session.closed:
                timeout = aiohttp.ClientTimeout(total=self.settings.request_timeout_seconds, connect=10)
                connector = aiohttp.TCPConnector(limit=30, ttl_dns_cache=300)
                self._session = aiohttp.ClientSession(timeout=timeout, connector=connector, headers=self._default_headers)
        return self._session

    async def close(self) -> None:
        for task in list(self._inflight.values()):
            task.cancel()
        self._inflight.clear()
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _log(self, service: str, url: str, method: str, status: int | None, ok: bool, duration_ms: int, error: str | None = None) -> None:
        # URL parametrlari (ularda maxfiy kalitlar bo‘lishi mumkin) logga yozilmaydi.
        endpoint = url.split("?", 1)[0]
        await self.repo.log_api(service, endpoint, method, status, ok, duration_ms, error)

    @staticmethod
    def _error_text(exc: BaseException) -> str:
        text = f"{type(exc).__name__}: {exc}"
        return text[:240]

    async def _coalesce(self, key: str, factory: Any) -> Any:
        """Bir xil kalitli parallel so‘rovlarni bitta tarmoq so‘roviga birlashtiradi."""
        async with self._inflight_lock:
            task = self._inflight.get(key)
            owner = task is None
            if owner:
                task = asyncio.create_task(factory())
                self._inflight[key] = task
        assert task is not None
        try:
            if owner:
                return await task
            return await asyncio.shield(task)
        finally:
            if owner:
                async with self._inflight_lock:
                    if self._inflight.get(key) is task:
                        self._inflight.pop(key, None)

    # ------------------------------------------------------------------
    # JSON GET
    # ------------------------------------------------------------------
    async def get_json(
        self,
        service: str,
        url: str,
        params: dict[str, Any] | None = None,
        ttl: int = 600,
        use_cache: bool = True,
        stale_ok: bool = True,
        headers: dict[str, str] | None = None,
        retries: int = 2,
        retry_on_429: bool = True,
    ) -> dict[str, Any]:
        norm = _normalize_params(params)
        cache_key = _make_cache_key(service, url, norm)
        cached: Any = None
        cached_stale = False
        cached_at: str | None = None
        if use_cache:
            cached, cached_stale, cached_at = await self.repo.db.cache_get(cache_key, allow_stale=True)
            if cached is not None and not cached_stale:
                result = dict(cached)
                result["_meta"] = {"cached": True, "stale": False, "fetched_at": cached_at}
                return result

        async def fetch() -> dict[str, Any]:
            session = await self._get_session()
            last_error: BaseException | None = None
            last_status: int | None = None
            for attempt in range(retries + 1):
                started = time.perf_counter()
                try:
                    async with session.get(url, params=norm, headers=headers) as response:
                        last_status = response.status
                        duration_ms = int((time.perf_counter() - started) * 1000)
                        if response.status == 200:
                            try:
                                data = await response.json(content_type=None)
                            except (json.JSONDecodeError, aiohttp.ContentTypeError, ValueError) as exc:
                                await self._log(service, url, "GET", response.status, False, duration_ms, f"JSON xatosi: {exc}")
                                raise ApiError("API noto‘g‘ri javob qaytardi", service, response.status) from exc
                            if not isinstance(data, dict):
                                raise ApiError("API kutilmagan javob qaytardi", service, response.status)
                            await self._log(service, url, "GET", response.status, True, duration_ms)
                            if use_cache:
                                await self.repo.db.cache_set(cache_key, data, ttl)
                            result = dict(data)
                            result["_meta"] = {"cached": False, "stale": False, "fetched_at": iso_utc()}
                            return result
                        body_preview = (await response.text(errors="ignore"))[:200].replace("\n", " ")
                        await self._log(service, url, "GET", response.status, False, duration_ms, f"HTTP {response.status}: {body_preview}")
                        last_error = ApiError(f"HTTP {response.status}", service, response.status)
                        if response.status == 429 and not retry_on_429:
                            raise last_error
                        if response.status not in (429, 500, 502, 503, 504):
                            raise last_error
                except ApiError:
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                    duration_ms = int((time.perf_counter() - started) * 1000)
                    last_error = exc
                    await self._log(service, url, "GET", None, False, duration_ms, self._error_text(exc))
                if attempt < retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))
            raise ApiError(str(last_error) if isinstance(last_error, ApiError) else "API bilan aloqa o‘rnatilmadi", service, last_status)

        try:
            data = await self._coalesce(cache_key, fetch)
            result = dict(data)
            meta = dict(result.get("_meta") or {})
            meta.setdefault("cached", False)
            meta.setdefault("stale", False)
            meta.setdefault("fetched_at", iso_utc())
            result["_meta"] = meta
            return result
        except Exception as exc:
            if cached is not None and stale_ok:
                logger.warning("%s API xatosi, eski kesh ishlatilmoqda: %s", service, type(exc).__name__)
                result = dict(cached)
                result["_meta"] = {
                    "cached": True, "stale": True, "fetched_at": cached_at,
                    "warning": "API vaqtincha javob bermadi; eski kesh ma’lumotlari ko‘rsatilmoqda.",
                }
                return result
            if isinstance(exc, ApiError):
                raise
            raise ApiError("API bilan aloqa o‘rnatilmadi", service) from exc

    # ------------------------------------------------------------------
    # MATN GET (RSS uchun)
    # ------------------------------------------------------------------
    async def get_text(
        self,
        service: str,
        url: str,
        headers: dict[str, str] | None = None,
        ttl: int = 600,
        use_cache: bool = True,
        retries: int = 1,
    ) -> str:
        cache_key = _make_cache_key(service, url, {}, body="text")
        cached: str | None = None
        if use_cache:
            payload, stale, _ = await self.repo.db.cache_get(cache_key, allow_stale=True)
            if isinstance(payload, dict) and isinstance(payload.get("text"), str):
                cached = payload["text"]
                if not stale:
                    return cached
        session = await self._get_session()
        last_error: BaseException | None = None
        last_status: int | None = None
        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                async with session.get(url, headers=headers) as response:
                    last_status = response.status
                    duration_ms = int((time.perf_counter() - started) * 1000)
                    text = await response.text(errors="replace")
                    if response.status == 200:
                        await self._log(service, url, "GET", response.status, True, duration_ms)
                        if use_cache:
                            await self.repo.db.cache_set(cache_key, {"text": text}, ttl)
                        return text
                    await self._log(service, url, "GET", response.status, False, duration_ms, f"HTTP {response.status}")
                    last_error = ApiError(f"HTTP {response.status}", service, response.status)
                    if response.status not in (429, 500, 502, 503, 504):
                        raise last_error
            except ApiError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                await self._log(service, url, "GET", None, False, duration_ms, self._error_text(exc))
                last_error = exc
            if attempt < retries:
                await asyncio.sleep(0.5 * (2 ** attempt))
        if cached:
            logger.warning("%s RSS manbasi xatosi, eski kesh ishlatilmoqda", service)
            return cached
        raise ApiError("RSS manbasiga ulanib bo‘lmadi", service, last_status)

    # ------------------------------------------------------------------
    # JSON POST (AI, tarjima)
    # ------------------------------------------------------------------
    async def post_json(
        self,
        service: str,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        retries: int = 1,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        session = await self._get_session()
        merged_headers = {"Content-Type": "application/json"}
        if headers:
            merged_headers.update(headers)
        last_error: BaseException | None = None
        last_status: int | None = None
        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                timeout = aiohttp.ClientTimeout(total=timeout_seconds or self.settings.request_timeout_seconds)
                async with session.post(url, json=payload, headers=merged_headers, timeout=timeout) as response:
                    last_status = response.status
                    duration_ms = int((time.perf_counter() - started) * 1000)
                    if response.status == 200:
                        try:
                            data = await response.json(content_type=None)
                        except (json.JSONDecodeError, aiohttp.ContentTypeError, ValueError) as exc:
                            await self._log(service, url, "POST", response.status, False, duration_ms, f"JSON xatosi: {exc}")
                            raise ApiError("AI API noto‘g‘ri javob qaytardi", service, response.status) from exc
                        await self._log(service, url, "POST", response.status, True, duration_ms)
                        return data if isinstance(data, dict) else {"data": data}
                    preview = (await response.text(errors="ignore"))[:200].replace("\n", " ")
                    await self._log(service, url, "POST", response.status, False, duration_ms, f"HTTP {response.status}: {preview}")
                    last_error = ApiError(f"HTTP {response.status}", service, response.status)
                    if response.status not in (429, 500, 502, 503, 504):
                        raise last_error
            except ApiError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                await self._log(service, url, "POST", None, False, duration_ms, self._error_text(exc))
                last_error = exc
            if attempt < retries:
                await asyncio.sleep(0.5 * (2 ** attempt))
        if isinstance(last_error, ApiError):
            raise last_error
        raise ApiError("AI API bilan aloqa o‘rnatilmadi", service, last_status)
