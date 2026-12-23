"""Yangiliklar va AI matnlarini o‘zbek tiliga tarjima qilish xizmati.

Tartib:
1. Agar AI API kaliti mavjud bo‘lsa — LLM orqali tarjima (aniqroq).
2. Aks holda yoki LLM xato bersa — MyMemory ochiq tarjima API si.
3. Ikkalasi ham ishlamasa — None (matn tarjima qilinmagan holda, asl tilda ko‘rsatiladi).

Natijalar `weather_cache` jadvalida 30 kun keshlanadi.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any

from config import Settings
from database.repository import Repository
from services.api_client import ApiClient, ApiError
from utils.helpers import strip_html, truncate

logger = logging.getLogger(__name__)

MYMEMORY_URL = "https://api.mymemory.translated.net/get"
TRANSLATION_TTL_SECONDS = 30 * 24 * 3600
MAX_CHUNK_CHARS = 450

LANG_NAMES = {
    "en": "ingliz",
    "ru": "rus",
    "uz": "o‘zbek",
}


def _clean_text(text: str) -> str:
    cleaned = strip_html(text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _chunks(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    """Matnni jumlalar/so‘zlar chegarasida bo‘laklarga ajratadi."""
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[.!?])\s+", text)
    result: list[str] = []
    current = ""
    for part in parts:
        while len(part) > limit:
            if current:
                result.append(current)
                current = ""
            result.append(part[:limit])
            part = part[limit:]
        if not part:
            continue
        if current and len(current) + 1 + len(part) > limit:
            result.append(current)
            current = part
        else:
            current = f"{current} {part}".strip()
    if current:
        result.append(current)
    return result or [text[:limit]]


class Translator:
    def __init__(self, settings: Settings, api: ApiClient, repo: Repository) -> None:
        self.settings = settings
        self.api = api
        self.repo = repo
        self._mymemory_cooldown_until: float = 0.0

    @staticmethod
    def _cache_key(text: str, source: str, target: str = "uz") -> str:
        raw = f"translate:{source}:{target}:{text}"
        return "tr_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def _cached(self, text: str, source: str, target: str) -> str | None:
        key = self._cache_key(text, source, target)
        payload, _, _ = await self.repo.db.cache_get(key, allow_stale=True)
        if isinstance(payload, dict) and isinstance(payload.get("text"), str) and payload["text"].strip():
            return payload["text"]
        return None

    async def _store(self, text: str, source: str, target: str, translated: str) -> None:
        key = self._cache_key(text, source, target)
        await self.repo.db.cache_set(key, {"text": translated}, TRANSLATION_TTL_SECONDS)

    async def _translate_llm(self, text: str, source: str) -> str | None:
        if not self.settings.ai_api_key:
            return None
        base_url = (self.settings.ai_base_url or "https://generativelanguage.googleapis.com/v1beta/openai/").rstrip("/")
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        source_name = LANG_NAMES.get(source, source)
        payload = {
            "model": self.settings.ai_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Siz professional tarjimonsiz. Berilgan matnni o‘zbek tiliga (lotin yozuvida) "
                        "aniq, tabiiy va ma’nosini buzmasdan tarjima qiling. Sarlavha uslubini saqlang. "
                        f"Manba tili: {source_name}. Faqat tarjima matnini qaytaring, hech qanday izoh yoki "
                        "qo‘shimcha yozmang."
                    ),
                },
                {"role": "user", "content": text},
            ],
            "temperature": 0.2,
            "max_tokens": 600,
        }
        try:
            data = await self.api.post_json(
                "translation_ai",
                url,
                payload,
                headers={"Authorization": f"Bearer {self.settings.ai_api_key}"},
                retries=0,
                timeout_seconds=25,
            )
            choices = data.get("choices") or []
            if choices:
                content = ((choices[0] or {}).get("message") or {}).get("content")
                if isinstance(content, str) and content.strip():
                    return content.strip().strip('"').strip()
        except ApiError as exc:
            logger.info("LLM tarjima xatosi: %s", exc)
        except Exception as exc:  # pragma: no cover - himoya
            logger.info("LLM tarjima kutilmagan xatosi: %s", type(exc).__name__)
        return None

    async def _translate_mymemory(self, text: str, source: str) -> str | None:
        if time.monotonic() < self._mymemory_cooldown_until:
            return None
        translated_parts: list[str] = []
        for chunk in _chunks(text):
            try:
                data = await self.api.get_json(
                    "translation",
                    MYMEMORY_URL,
                    params={"q": chunk, "langpair": f"{source}|uz"},
                    ttl=TRANSLATION_TTL_SECONDS,
                    use_cache=False,
                    stale_ok=False,
                    retries=0,
                    retry_on_429=False,
                )
            except ApiError as exc:
                if exc.status == 429:
                    self._mymemory_cooldown_until = time.monotonic() + 1800
                    logger.warning("MyMemory HTTP 429: 30 daqiqalik tanaffus yoqildi")
                else:
                    logger.info("MyMemory tarjima xatosi: %s", exc)
                return None
            status = data.get("responseStatus")
            response_data = data.get("responseData") or {}
            translated = str(response_data.get("translatedText") or "").strip()
            if str(status) != "200" or not translated or "MYMEMORY WARNING" in translated.upper():
                logger.info("MyMemory foydali tarjima qaytarmadi (holat: %s)", status)
                return None
            translated_parts.append(translated)
        result = " ".join(translated_parts).strip()
        return result or None

    async def translate(self, text: str, source_lang: str | None, target: str = "uz") -> str | None:
        """Matnni o‘zbek tiliga tarjima qiladi; imkonsiz bo‘lsa None qaytaradi."""
        cleaned = _clean_text(text)
        if not cleaned:
            return ""
        source = (source_lang or "en").lower()[:5]
        if source == target:
            return cleaned
        if source not in {"en", "ru", "uz"}:
            source = "en"
        cleaned = truncate(cleaned, 600)
        cached = await self._cached(cleaned, source, target)
        if cached:
            return cached
        translated = await self._translate_llm(cleaned, source)
        if not translated:
            translated = await self._translate_mymemory(cleaned, source)
        if not translated:
            return None
        translated = re.sub(r"\s+", " ", translated).strip()
        if not translated:
            return None
        await self._store(cleaned, source, target, translated)
        return translated
