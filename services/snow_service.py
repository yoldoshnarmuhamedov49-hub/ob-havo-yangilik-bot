"""Qor prognozi bilan ishlash (yomg‘irdan mutlaqo alohida)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from services.forecast_parser import forecast_now, hourly_rows
from services.precipitation_service import (
    DEFAULT_HEAVY_RAIN_MM,
    DEFAULT_HEAVY_SNOW_CM,
    build_precipitation_events,
    classify_precipitation_hour,
)
from utils.helpers import to_float, to_int


class SnowService:
    """Faqat 'snow' turidagi hodisalarni ajratib beradi.

    Qor harorat bo‘yicha taxmin qilinmaydi: faqat API ning qor kodlari yoki
    snowfall ko‘rsatkichi asos qilinadi.
    """

    @staticmethod
    def get_events(
        data: dict[str, Any],
        now: datetime | None = None,
        heavy_rain_mm: float = DEFAULT_HEAVY_RAIN_MM,
        heavy_snow_cm: float = DEFAULT_HEAVY_SNOW_CM,
        horizon_hours: int = 72,
    ) -> list[dict[str, Any]]:
        events = build_precipitation_events(
            data, now=now, heavy_rain_mm=heavy_rain_mm, heavy_snow_cm=heavy_snow_cm, horizon_hours=horizon_hours
        )
        return [event for event in events if event["event_type"] == "snow"]

    @staticmethod
    def summarize_day(events: list[dict[str, Any]], day: date) -> dict[str, Any]:
        matched: list[dict[str, Any]] = []
        for event in events:
            start_day = event["start"].date()
            end_day = (event["end"] - timedelta(seconds=1)).date()
            if start_day <= day <= end_day:
                matched.append(event)
        if not matched:
            return {
                "expected": False, "events": [], "probability": 0, "amount": 0.0,
                "start": None, "end": None, "label": None,
            }
        matched.sort(key=lambda e: e["start"])
        return {
            "expected": True,
            "events": matched,
            "probability": max(int(e["probability"]) for e in matched),
            "amount": round(sum(float(e["expected_amount"]) for e in matched), 2),
            "start": matched[0]["start"],
            "end": max(e["end"] for e in matched),
            "label": matched[0]["label"],
        }

    @staticmethod
    def hourly_outlook(data: dict[str, Any], now: datetime | None = None, hours: int = 24, min_probability: int = 20) -> list[dict[str, Any]]:
        now_local = forecast_now(data, now)
        floor_now = now_local.replace(minute=0, second=0, microsecond=0)
        end = floor_now + timedelta(hours=hours)
        result: list[dict[str, Any]] = []
        for row in hourly_rows(data):
            if row["time"] < floor_now or row["time"] >= end:
                continue
            category, kind = classify_precipitation_hour(row)
            if category != "snow":
                continue
            probability = to_int(row.get("precipitation_probability"), 0) or 0
            amount = to_float(row.get("snowfall"), 0.0) or 0.0
            if probability < min_probability and amount < 0.05:
                continue
            result.append({
                "time": row["time"],
                "probability": probability,
                "amount": round(amount, 2),
                "kind": kind,
            })
        return result

    @staticmethod
    def next_event(events: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any] | None:
        if now is None:
            return events[0] if events else None
        for event in events:
            if event["end"] > now:
                return event
        return None
