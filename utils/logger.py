"""Meteora AI — loglash tizimi.

Maxfiy ma'lumotlar (token, API kalit) logga yozilmasligi uchun barcha
yozuvlar maxsus filtrdan o'tadi.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path
from typing import Iterable

_PATTERNS: tuple[tuple[str, str], ...] = (
    ("bot", r"bot\d{6,}:[A-Za-z0-9_-]{20,}"),
    ("api", r"sk-[A-Za-z0-9_-]{16,}"),
    ("bearer", r"Bearer\s+[A-Za-z0-9._\-]{16,}"),
)


class SecretRedactionFilter(logging.Filter):
    """Log matnidan maxfiy ma'lumotlarni yashiradi."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s and len(s) >= 6]

    def _redact(self, text: str) -> str:
        import re

        for secret in self._secrets:
            text = text.replace(secret, "[YASHIRINGAN]")
        for _, pattern in _PATTERNS:
            text = re.sub(pattern, "[YASHIRINGAN]", text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            record.msg = self._redact(message)
            record.args = ()
        except Exception:  # pragma: no cover - loglash hech qachon yiqilmasin
            record.msg = "[log formatlash xatosi]"
            record.args = ()
        return True


def setup_logging(
    level: str = "INFO",
    log_dir: Path | None = None,
    secrets: Iterable[str] = (),
) -> logging.Logger:
    """Root loggerni stdout va (iloji bo'lsa) aylanadigan faylga sozlaydi."""
    logger = logging.getLogger()
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = SecretRedactionFilter(secrets)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    if log_dir is not None:
        try:
            log_dir = Path(log_dir)
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                log_dir / "meteora.log",
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)
            logger.addHandler(file_handler)
        except OSError as exc:
            logger.warning("Log faylini ochib bo‘lmadi, faqat stdout ishlatiladi: %s", exc)

    # Shovqinli kutubxonalar
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
    logging.getLogger("apscheduler.scheduler").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    return logger
