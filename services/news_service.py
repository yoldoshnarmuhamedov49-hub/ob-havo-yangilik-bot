"""RSS yangiliklarini yig‘ish, o‘zbekchaga tarjima qilish va yetkazib berish."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any

import feedparser
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import Settings
from database.repository import Repository
from services.alert_service import AlertService
from services.api_client import ApiClient, ApiError
from services.translator import Translator
from utils.constants import NEWS_CATEGORIES
from utils.helpers import esc, strip_html, truncate
from utils.time_utils import format_updated_time, get_zone, iso_utc, parse_utc

logger = logging.getLogger(__name__)

MAX_ENTRIES_PER_SOURCE = 20
MAX_TRANSLATIONS_PER_RUN = 15
NEWS_FETCH_CONCURRENCY = 4


def news_category_label(category: str | None) -> str:
    return NEWS_CATEGORIES.get(category or "", "📰 Yangiliklar")


def _entry_published(entry: Any) -> str | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat(timespec="seconds")
            except (TypeError, ValueError):
                pass
    raw = entry.get("published") or entry.get("updated")
    parsed_dt = parse_utc(str(raw)) if raw else None
    return iso_utc(parsed_dt) if parsed_dt else None


def _make_guid(source_url: str, entry: Any, title: str, published_at: str | None) -> str:
    raw = (
        entry.get("id")
        or entry.get("guid")
        or entry.get("link")
        or f"{source_url}|{title}|{published_at or ''}"
    )
    raw = str(raw).strip()
    if len(raw) > 400 or not raw:
        raw = hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()
    return raw


def _safe_link(link: Any) -> str | None:
    text = str(link or "").strip()
    if text.startswith(("http://", "https://")):
        return text[:900]
    return None


def format_news_item(item: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    """Bitta yangilikni HTML matn va manba tugmasi ko‘rinishida qaytaradi."""
    category_label = news_category_label(item.get("category"))
    source_language = (item.get("source_language") or item.get("language") or "uz").lower()
    translated_title = (item.get("translated_title") or "").strip()
    translated_summary = (item.get("translated_summary") or "").strip()
    original_title = (item.get("title") or "").strip()
    original_summary = strip_html(item.get("summary") or "")

    title = translated_title or original_title
    if source_language != "uz":
        summary = translated_summary
    else:
        summary = original_summary
    if not summary and translated_summary and source_language == "uz":
        summary = translated_summary

    lines = [f"📰 <b>{esc(category_label)}</b>", ""]
    lines.append(f"<b>{esc(title)}</b>")
    lines.append("")
    if summary:
        lines.append(esc(truncate(summary, 420)))
        lines.append("")
    if source_language != "uz" and not translated_title:
        lines.append("🌐 <i>Manba tili o‘zbekcha emas; tarjima hozircha mavjud emas.</i>")
        lines.append("")
    source_name = item.get("source_name") or "RSS manbasi"
    published = parse_utc(item.get("published_at") or item.get("fetched_at"))
    time_text = ""
    if published:
        time_text = format_updated_time(published.astimezone(get_zone("Asia/Tashkent")))
    footer = f"🌐 Manba: {esc(source_name)}"
    if time_text:
        footer += f" · 🕒 {esc(time_text)}"
    lines.append(footer)

    link = _safe_link(item.get("link"))
    markup: InlineKeyboardMarkup | None = None
    if link:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🔗 Manbani o‘qish", url=link)]]
        )
    return "\n".join(lines).strip(), markup


class NewsService:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        api: ApiClient,
        translator: Translator,
        alert_service: AlertService | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.api = api
        self.translator = translator
        self.alert_service = alert_service

    def set_alert_service(self, alert_service: AlertService) -> None:
        self.alert_service = alert_service

    # ------------------------------------------------------------------
    # RSS yig‘ish
    # ------------------------------------------------------------------
    async def _fetch_source(self, source: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
        url = str(source.get("url") or "")
        name = str(source.get("name") or "RSS")
        try:
            raw = await self.api.get_text("rss", url, ttl=600, use_cache=True, retries=1)
        except ApiError as exc:
            return [], f"{name}: {exc}"
        except Exception as exc:  # pragma: no cover - himoya
            return [], f"{name}: {type(exc).__name__}"
        try:
            feed = await asyncio.to_thread(feedparser.parse, raw)
        except Exception as exc:
            return [], f"{name}: RSS tahlilida xato ({type(exc).__name__})"
        entries = list(feed.entries or [])[:MAX_ENTRIES_PER_SOURCE]
        if not entries:
            return [], f"{name}: RSS bo‘sh yoki noto‘g‘ri formatda"
        parsed: list[dict[str, Any]] = []
        for entry in entries:
            title = strip_html(entry.get("title") or "")
            if not title:
                continue
            published_at = _entry_published(entry)
            link = _safe_link(entry.get("link"))
            summary = strip_html(entry.get("summary") or entry.get("description") or "")
            parsed.append(
                {
                    "guid": _make_guid(url, entry, title, published_at),
                    "title": truncate(title, 250),
                    "summary": truncate(summary, 600),
                    "link": link,
                    "published_at": published_at,
                }
            )
        return parsed, None

    async def _store_source_items(self, source: dict[str, Any]) -> tuple[list[int], str | None]:
        entries, error = await self._fetch_source(source)
        if error:
            return [], error
        new_ids: list[int] = []
        for entry in entries:
            existing = await self.repo.news_item_exists(entry["guid"])
            if existing:
                continue
            news_id, inserted = await self.repo.insert_news_item(
                source_id=int(source["id"]),
                guid=entry["guid"],
                title=entry["title"],
                summary=entry["summary"],
                link=entry["link"],
                published_at=entry["published_at"],
                category=str(source.get("category") or "world"),
                language=str(source.get("language") or "en"),
            )
            if inserted:
                new_ids.append(news_id)
        return new_ids, None

    async def translate_pending(self, limit: int = MAX_TRANSLATIONS_PER_RUN) -> int:
        """Tarjima qilinmagan chet tilidagi yangiliklarni o‘zbekchaga o‘giradi."""
        rows = await self.repo.get_untranslated_news(limit=limit)
        translated_count = 0
        for row in rows:
            lang = (row.get("language") or "en").lower()
            title = row.get("title") or ""
            summary = row.get("summary") or ""
            uz_title = await self.translator.translate(title, lang)
            if not uz_title:
                # Tarjima xizmati ishlamasa, keyingi ishga o‘tamiz; keyinroq qayta urinamiz.
                continue
            uz_summary = ""
            if summary:
                uz_summary = await self.translator.translate(summary, lang) or ""
            await self.repo.update_news_translation(int(row["id"]), uz_title, uz_summary, "uz")
            translated_count += 1
        return translated_count

    async def fetch_all(self, deliver: bool = False, translate: bool = True) -> dict[str, Any]:
        sources = await self.repo.list_news_sources(enabled_only=True)
        if not sources:
            return {"sources": 0, "new": 0, "translated": 0, "delivered": 0, "errors": []}
        semaphore = asyncio.Semaphore(NEWS_FETCH_CONCURRENCY)

        async def worker(src: dict[str, Any]) -> tuple[list[int], str | None]:
            async with semaphore:
                return await self._store_source_items(src)

        results = await asyncio.gather(*(worker(src) for src in sources), return_exceptions=True)
        new_ids: list[int] = []
        errors: list[str] = []
        for result in results:
            if isinstance(result, BaseException):
                errors.append(type(result).__name__)
                continue
            ids, error = result
            new_ids.extend(ids)
            if error:
                errors.append(error)
        if errors:
            logger.warning("RSS manbalarida xatolar: %s", "; ".join(errors[:5]))
        translated = await self.translate_pending() if translate else 0
        delivered = 0
        if deliver and new_ids:
            delivered = await self.deliver_new_items(new_ids)
        return {
            "sources": len(sources),
            "new": len(new_ids),
            "translated": translated,
            "delivered": delivered,
            "errors": errors,
        }

    # ------------------------------------------------------------------
    # Yetkazib berish
    # ------------------------------------------------------------------
    async def deliver_new_items(self, news_ids: list[int], per_user_limit: int = 3) -> int:
        if not self.alert_service or not news_ids:
            return 0
        items: list[dict[str, Any]] = []
        for news_id in dict.fromkeys(news_ids):
            item = await self.repo.get_news_item(news_id)
            if item:
                items.append(item)
        if not items:
            return 0
        items.sort(key=lambda i: (i.get("published_at") or "", int(i["id"])))
        users = await self.repo.get_news_subscribers()
        sent_total = 0
        for user in users:
            user_id = int(user["user_id"])
            sent_for_user = 0
            for item in items:
                if await self.repo.is_news_delivered(int(item["id"]), user_id):
                    continue
                if sent_for_user >= per_user_limit:
                    # Keyingi safar eski yangiliklar to‘planib qolmasligi uchun yetkazilgan deb belgilanadi.
                    await self.repo.mark_news_delivered(int(item["id"]), user_id)
                    continue
                text, markup = format_news_item(item)
                ok = await self.alert_service.send_text(user_id, text, markup)
                await self.repo.mark_news_delivered(int(item["id"]), user_id)
                if ok:
                    sent_for_user += 1
                    sent_total += 1
                await asyncio.sleep(0.05)
        return sent_total

    async def deliver_one_to_user(self, user_id: int, item: dict[str, Any]) -> bool:
        if not self.alert_service:
            return False
        text, markup = format_news_item(item)
        ok = await self.alert_service.send_text(user_id, text, markup)
        if ok:
            await self.repo.mark_news_delivered(int(item["id"]), user_id)
        return ok

    # ------------------------------------------------------------------
    # Foydalanuvchi uchun so‘nggi yangiliklar
    # ------------------------------------------------------------------
    async def get_latest(self, category: str | None, limit: int = 5) -> list[dict[str, Any]]:
        items = await self.repo.get_news_items(category=category, limit=limit)
        if items:
            return items
        # Bo‘sh bo‘lsa, shu turkum manbalarini darhol yuklab ko‘ramiz.
        sources = [
            s for s in await self.repo.list_news_sources(enabled_only=True)
            if category is None or s.get("category") == category
        ]
        if sources:
            for source in sources[:5]:
                await self._store_source_items(source)
            await self.translate_pending(limit=8)
            items = await self.repo.get_news_items(category=category, limit=limit)
        return items
