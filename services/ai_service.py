"""Meteora AI suhbat yordamchisi: LLM (ixtiyoriy) va ichki ob-havo yordamchisi.

- Barcha javoblar faqat haqiqiy API ma’lumotlariga asoslanadi.
- LLM kaliti bo‘lmasa yoki LLM xato bersa, ichki o‘zbekcha yordamchi javob beradi.
- API ishlamasa, yordamchi buni ochiq aytadi va ma’lumotni o‘ylab topmaydi.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from config import Settings
from database.repository import Repository
from services.air_quality_service import AirQualityService
from services.api_client import ApiClient, ApiError
from services.bundle import load_weather_bundle
from services.forecast_parser import current_row, daily_rows, forecast_now, hourly_rows
from services.precipitation_service import daily_precipitation_summary
from services.weather_service import WeatherService
from utils.constants import AI_DEFAULT_SYSTEM_PROMPT, UZBEK_CITIES
from utils.helpers import (
    aqi_category,
    esc,
    fmt_num,
    fmt_percent,
    fmt_precip,
    fmt_pressure,
    fmt_snow,
    fmt_temp,
    fmt_visibility,
    fmt_wave_height,
    fmt_wind,
    wind_direction_label,
    weather_info,
)
from utils.time_utils import format_date_uz, format_short_date_uz, format_time
from utils.weather_text import (
    build_ai_context,
    format_air_quality,
    format_alerts_overview,
    format_forecast,
    format_today_weather,
)

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 600


def _norm(text: str) -> str:
    """Qidiruv uchun matnni normallashtiradi (apostroflar olib tashlanadi)."""
    lowered = (text or "").lower()
    lowered = re.sub(r"[‘’ʻ'`´]", "", lowered)
    lowered = re.sub(r"\s+", " ", lowered)
    return lowered.strip()


def detect_city_in_question(question: str) -> dict[str, Any] | None:
    normalized = _norm(question)
    for city in UZBEK_CITIES:
        if _norm(city["name"]) in normalized:
            return city
    return None


def _clothing_advice(feels_like: float | None) -> str:
    if feels_like is None:
        return "Harorat ma’lumoti asosida kiyim tanlang."
    if feels_like >= 32:
        return "Yengil, nafas oladigan kiyim kiying, bosh kiyim taqing va ko‘p suv iching."
    if feels_like >= 22:
        return "Yengil kiyim yetarli; kechqurun yengil ustki kiyim olishingiz mumkin."
    if feels_like >= 12:
        return "Yengil kurtka yoki sviter, uzun shim qulay bo‘ladi."
    if feels_like >= 3:
        return "Issiq kurtka yoki palto, yoping‘ich va qulay poyabzal tanlang."
    if feels_like >= -8:
        return "Qalin kurtka, qalpoq, sharf va qo‘lqop kiying."
    return "Juda issiq kiyim: bir necha qavat, qalpoq, sharf va issiq qo‘lqop zarur."


def _hour_range_24(rows: list[dict[str, Any]], now_local: datetime) -> list[dict[str, Any]]:
    start = now_local.replace(minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=24)
    return [r for r in rows if start <= r["time"] < end]


def _time_ref(dt: datetime, now_local: datetime) -> str:
    delta_days = (dt.date() - now_local.date()).days
    if delta_days == 0:
        return dt.strftime("%H:%M")
    if delta_days == 1:
        return f"ertaga, {dt.strftime('%H:%M')}"
    return f"{format_short_date_uz(dt.date())}, {dt.strftime('%H:%M')}"


def _window(start: datetime, end: datetime, now_local: datetime) -> str:
    return f"{_time_ref(start, now_local)} – {_time_ref(end, now_local)}"


def _strip_city_word(question: str) -> str:
    return _norm(question)


class AIService:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        api: ApiClient,
        weather_service: WeatherService,
        air_service: AirQualityService,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.api = api
        self.weather_service = weather_service
        self.air_service = air_service

    # ------------------------------------------------------------------
    # Tashqi LLM
    # ------------------------------------------------------------------
    async def _ask_llm(self, question: str, context: str, ai_settings: dict[str, Any]) -> str | None:
        if not self.settings.ai_api_key:
            return None
        base_url = str(ai_settings.get("base_url") or self.settings.ai_base_url or "https://generativelanguage.googleapis.com/v1beta/openai/").rstrip("/")
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        model = str(ai_settings.get("model") or self.settings.ai_model or "gemini-2.5-flash")
        system_prompt = str(ai_settings.get("system_prompt") or AI_DEFAULT_SYSTEM_PROMPT)
        try:
            temperature = float(ai_settings.get("temperature", 0.3))
        except (TypeError, ValueError):
            temperature = 0.3
        temperature = max(0.0, min(2.0, temperature))
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        system_prompt
                        + "\n\nQuyida faqat haqiqiy API ma’lumotlari berilgan. Javobni faqat shu ma’lumotlarga "
                        "asoslab, o‘zbek tilida (lotin yozuvida), oddiy matn ko‘rinishida bering. Ma’lumotda "
                        "bo‘lmagan narsani o‘ylab topmang.\n\n=== HAQIQIY MA’LUMOTLAR ===\n"
                        + context
                    ),
                },
                {"role": "user", "content": question},
            ],
            "temperature": temperature,
            "max_tokens": 650,
        }
        try:
            data = await self.api.post_json(
                "ai",
                url,
                payload,
                headers={"Authorization": f"Bearer {self.settings.ai_api_key}"},
                retries=1,
                timeout_seconds=40,
            )
        except ApiError as exc:
            logger.warning("LLM so‘rovi muvaffaqiyatsiz: %s", exc)
            return None
        except Exception as exc:  # pragma: no cover - himoya
            logger.warning("LLM so‘rovida kutilmagan xato: %s", type(exc).__name__)
            return None
        choices = data.get("choices") or []
        if not choices:
            return None
        content = ((choices[0] or {}).get("message") or {}).get("content")
        if not isinstance(content, str):
            return None
        content = content.strip()
        return content or None

    # ------------------------------------------------------------------
    # Asosiy kirish nuqtasi
    # ------------------------------------------------------------------
    async def answer(
        self,
        user_id: int,
        question: str,
        location: dict[str, Any],
        user_settings: dict[str, Any],
        now: datetime | None = None,
    ) -> str:
        ai_settings = await self.repo.get_ai_settings()
        if not int(ai_settings.get("enabled", 1) or 0):
            return (
                "🤖 Meteora AI hozircha administrator tomonidan vaqtincha o‘chirilgan.\n"
                "Ob-havo bo‘limlari avvalgidek ishlaydi."
            )

        clean_question = re.sub(r"\s+", " ", str(question or "")).strip()[:MAX_QUESTION_CHARS]
        if not clean_question:
            return "✍️ Iltimos, ob-havo bo‘yicha savolingizni yozing. Masalan: «Ertaga yomg‘ir yog‘adimi?»"

        limit = int(ai_settings.get("max_requests_per_day") or 20)
        used = await self.repo.get_ai_usage(user_id)
        if used >= limit:
            return (
                f"⏳ Kunlik AI limitiga yetdingiz ({limit} ta so‘rov). Limit ertaga yangilanadi.\n"
                "Boshqa ob-havo bo‘limlari cheklovsiz ishlayveradi."
            )
        await self.repo.increment_ai_usage(user_id)

        units = str(user_settings.get("units") or "metric")
        city_override = detect_city_in_question(clean_question)
        if city_override:
            city_name = city_override["name"]
            latitude = float(city_override["lat"])
            longitude = float(city_override["lon"])
        else:
            city_name = str(location.get("city_name") or "Shahar")
            latitude = float(location["latitude"])
            longitude = float(location["longitude"])

        bot_settings = await self.repo.get_bot_settings()
        try:
            bundle = await load_weather_bundle(
                self.weather_service,
                self.air_service,
                latitude,
                longitude,
                bot_settings,
                now=now,
                need_air=True,
                need_marine=True,
            )
        except ApiError as exc:
            logger.warning("AI uchun ob-havo API xatosi: %s", exc)
            return (
                "⚠️ Ob-havo ma’lumotlarini hozircha olib bo‘lmadi (API vaqtincha javob bermadi).\n"
                "Iltimos, biroz keyin qayta urinib ko‘ring."
            )

        forecast = bundle["forecast"]
        now_local: datetime = bundle["now"]
        stale_prefix = ""
        if bundle.get("stale"):
            stale_prefix = ""

        # 1. Tashqi LLM mavjud bo‘lsa
        if self.settings.ai_api_key:
            context = build_ai_context(
                forecast, city_name, units, bundle.get("air"), bundle["events"], bundle["hazards"], now=now_local
            )
            llm_text = await self._ask_llm(clean_question, context, ai_settings)
            if llm_text:
                return stale_prefix + esc(llm_text)
            internal = self._internal_answer(clean_question, city_name, units, bundle, now_local)
            return (
                stale_prefix
                + "⚠️ <i>Tashqi AI xizmatiga ulanib bo‘lmadi; ichki ob-havo yordamchisi javobi:</i>\n\n"
                + internal
            )

        # 2. Ichki yordamchi
        internal = self._internal_answer(clean_question, city_name, units, bundle, now_local)
        return stale_prefix + internal

    # ------------------------------------------------------------------
    # Ichki yordamchi
    # ------------------------------------------------------------------
    def _internal_answer(
        self,
        question: str,
        city_name: str,
        units: str,
        bundle: dict[str, Any],
        now_local: datetime,
    ) -> str:
        q = _strip_city_word(question)
        forecast = bundle["forecast"]
        events = bundle["events"]
        hazards = bundle["hazards"]
        air = bundle.get("air")

        # Mavzu bo‘yicha kalit so‘zlar
        if any(k in q for k in ("qor", "qormi", "qor yog")):
            return self._snow_answer(city_name, units, forecast, events, now_local)
        if any(k in q for k in ("yomg", "jala", "soyabon", "yogin", "yog‘in")):
            return self._rain_answer(city_name, units, forecast, events, now_local)
        if any(k in q for k in ("ogohlantir", "xavf", "alert", "muhim")):
            return format_alerts_overview(forecast, city_name, units, events, hazards, now=now_local)
        if any(k in q for k in ("havo sifati", "iflos", "tutun", "chang", "pm2", "pm10")) or re.search(r"\baqi\b", q):
            return self._air_answer(city_name, units, air)
        if any(k in q for k in ("to‘lqin", "to'lqin", "tolqin", "dengiz", "inqiroz")):
            return self._waves_answer(city_name, units, bundle.get("marine"))
        if any(k in q for k in ("shamol", "esadi", "gust")):
            return self._wind_answer(city_name, units, forecast, hazards, now_local)
        if any(k in q for k in ("quyosh", "kun chiq", "kun bot")):
            return self._sun_answer(city_name, forecast, now_local)
        if any(k in q for k in ("14 kun", "14kun", "ikki hafta", "2 hafta")):
            return format_forecast(forecast, city_name, units, days=14, now=now_local)
        if any(k in q for k in ("3 kun", "3kun", "uch kun")):
            return format_forecast(forecast, city_name, units, days=3, now=now_local)
        if any(k in q for k in ("hafta", "7 kun", "7kun", "yetti kun")):
            return format_forecast(forecast, city_name, units, days=7, now=now_local)
        if any(k in q for k in ("ertaga", "tonga")):
            return self._tomorrow_answer(city_name, units, forecast, now_local)
        if "bugun" in q:
            return format_today_weather(forecast, city_name, units, air=air, now=now_local)
        if any(k in q for k in ("harorat", "issiq", "sovuq", "kiyim", "termometr", "necha daraja", "nima kiy")):
            return self._temp_answer(city_name, units, forecast, hazards, now_local)
        if any(k in q for k in ("salom", "assalom", "hayrli", "qalaysan", "yaxshimisan")):
            return self._greeting_answer(city_name, units, forecast, now_local)
        return self._general_answer(city_name, units, forecast, events, now_local)

    # --- alohida javoblar -------------------------------------------------
    def _current_lines(self, forecast: dict[str, Any], city_name: str, units: str, now_local: datetime) -> list[str]:
        cur = current_row(forecast)
        desc, emoji = weather_info(cur.get("weather_code"), cur.get("is_day"))
        lines = [
            f"<b>{emoji} {esc(city_name)} — hozirgi ob-havo</b>",
            f"🌡 Harorat: <b>{fmt_temp(cur.get('temperature'), units)}</b> "
            f"(his qilinadi {fmt_temp(cur.get('apparent_temperature'), units)})",
            f"{emoji} Holat: {esc(desc)}",
            f"🌬 Shamol: {fmt_wind(cur.get('wind_speed'), units)}, {esc(wind_direction_label(cur.get('wind_direction')))}",
            f"💧 Namlik: {fmt_percent(cur.get('humidity'))} · ☁️ Bulutlilik: {fmt_percent(cur.get('cloud_cover'))}",
            f"🔽 Bosim: {fmt_pressure(cur.get('pressure'))} · 🌧 Yog‘in: {fmt_precip(cur.get('precipitation'), units)}",
        ]
        today_str = now_local.date().isoformat()
        today = next((d for d in daily_rows(forecast) if d["date"] == today_str), None)
        if today:
            lines.append(
                f"📅 Bugun: {fmt_temp(today.get('temp_max'), units)} / {fmt_temp(today.get('temp_min'), units)}, "
                f"quyosh {format_time(today.get('sunrise'))} – {format_time(today.get('sunset'))}"
            )
        return lines

    def _snow_answer(
        self, city_name: str, units: str, forecast: dict[str, Any], events: list[dict[str, Any]], now_local: datetime
    ) -> str:
        snow_events = [e for e in events if e["event_type"] == "snow" and e["end"] > now_local][:3]
        lines = [f"<b>❄️ Qor bo‘yicha javob — {esc(city_name)}</b>", ""]
        if not snow_events:
            lines.append("Keyingi 72 soat uchun prognozda qor yog‘ishi aniqlanmadi (API qor signali bermadi).")
        else:
            for event in snow_events:
                lines.append(f"❄️ <b>{esc(event.get('label') or 'Qor')}</b>: {_window(event['start'], event['end'], now_local)}")
                lines.append(
                    f"   📊 Ehtimol: <b>{int(event.get('probability') or 0)}%</b> · "
                    f"💧 Miqdor: <b>{fmt_snow(event.get('expected_amount'), units)}</b>"
                )
                lines.append("")
            lines.append("💡 Issiq kiyinib, yo‘lda ehtiyotkorlik bilan harakatlaning.")
            lines.append("")
        lines.append(
            "<i>Eslatma: qor faqat API ning qor kodlari yoki qor miqdori signali asosida aniqlanadi; "
            "haroratning pastligi o‘zi qor yog‘ishini anglatmaydi.</i>"
        )
        return "\n".join(lines)

    def _rain_answer(
        self, city_name: str, units: str, forecast: dict[str, Any], events: list[dict[str, Any]], now_local: datetime
    ) -> str:
        rain_events = [e for e in events if e["event_type"] in ("rain", "freezing_rain") and e["end"] > now_local][:3]
        lines = [f"<b>🌧 Yomg‘ir bo‘yicha javob — {esc(city_name)}</b>", ""]
        if not rain_events:
            lines.append("Keyingi 72 soat uchun prognozda yomg‘ir hodisasi aniqlanmadi (API signal bermadi).")
        else:
            for event in rain_events:
                kind_label = "Muzli yog‘ingarchilik" if event["event_type"] == "freezing_rain" else (event.get("label") or "Yomg‘ir")
                lines.append(f"🌧 <b>{esc(kind_label)}</b>: {_window(event['start'], event['end'], now_local)}")
                lines.append(
                    f"   📊 Ehtimol: <b>{int(event.get('probability') or 0)}%</b> · "
                    f"💧 Miqdor: <b>{fmt_precip(event.get('expected_amount'), units)}</b>"
                )
                lines.append("")
            lines.append("💡 Soyabon olib yuring; kuchli yomg‘ir paytida yo‘l sirti sirpanchiq bo‘lishi mumkin.")
        mixed = [e for e in events if e["event_type"] == "mixed" and e["end"] > now_local][:1]
        if mixed:
            lines.append(
                f"\n🌧❄️ Aralash yog‘ingarchilik ham qayd etilgan: {_window(mixed[0]['start'], mixed[0]['end'], now_local)} "
                f"(ehtimol {int(mixed[0].get('probability') or 0)}%)."
            )
        unknown = [e for e in events if e["event_type"] == "unknown" and e["end"] > now_local][:1]
        if unknown:
            lines.append(
                f"\n🌫 Turi noaniq yog‘in signali ham bor: {_window(unknown[0]['start'], unknown[0]['end'], now_local)} "
                f"(ehtimol {int(unknown[0].get('probability') or 0)}%)."
            )
        return "\n".join(lines)

    def _tomorrow_answer(self, city_name: str, units: str, forecast: dict[str, Any], now_local: datetime) -> str:
        tomorrow_date = now_local.date() + timedelta(days=1)
        tomorrow_str = tomorrow_date.isoformat()
        row = next((d for d in daily_rows(forecast) if d["date"] == tomorrow_str), None)
        if not row:
            return "ℹ️ Ertangi kun uchun ma’lumot API javobida mavjud emas."
        desc, emoji = weather_info(row.get("weather_code"), 1)
        summary = next((s for s in daily_precipitation_summary(forecast, now_local) if s["date"] == tomorrow_str), None)
        lines = [
            f"<b>📅 Ertaga ({format_date_uz(tomorrow_date)}) — {esc(city_name)}</b>",
            f"{emoji} {esc(desc)}",
            f"🌡 Harorat: <b>{fmt_temp(row.get('temp_max'), units)}</b> / {fmt_temp(row.get('temp_min'), units)}",
        ]
        if summary:
            rain_text = f"🌧 Yomg‘ir ehtimoli: <b>{summary['rain_probability']}%</b>"
            if summary["snow_probability"] is not None:
                rain_text += f" · ❄️ Qor ehtimoli: <b>{summary['snow_probability']}%</b>"
            lines.append(rain_text)
        lines.append(
            f"🌬 Shamol: {fmt_wind(row.get('wind_speed_max'), units)} gacha "
            f"(shiddat {fmt_wind(row.get('wind_gusts_max'), units)})"
        )
        lines.append(f"🌅 Quyosh: {format_time(row.get('sunrise'))} – {format_time(row.get('sunset'))}")
        feels = row.get("feels_max")
        lines.append("💡 " + _clothing_advice(feels if feels is not None else row.get("temp_max")))
        lines.append("\n<i>ℹ️ Prognoz taxminiy bo‘lishi mumkin.</i>")
        return "\n".join(lines)

    def _wind_answer(
        self, city_name: str, units: str, forecast: dict[str, Any], hazards: list[dict[str, Any]], now_local: datetime
    ) -> str:
        cur = current_row(forecast)
        upcoming = _hour_range_24(hourly_rows(forecast), now_local)
        max_wind = max((float(r["wind_speed"] or 0) for r in upcoming), default=None)
        max_gust_row = max(upcoming, key=lambda r: float(r.get("wind_gusts") or 0), default=None)
        lines = [
            f"<b>🌬 Shamol bo‘yicha javob — {esc(city_name)}</b>",
            f"Hozir: {fmt_wind(cur.get('wind_speed'), units)}, {esc(wind_direction_label(cur.get('wind_direction')))} "
            f"(shiddat {fmt_wind(cur.get('wind_gusts'), units)})",
        ]
        if max_wind is not None:
            lines.append(f"Keyingi 24 soatda eng kuchli shamol: {fmt_wind(max_wind, units)} gacha")
        if max_gust_row is not None:
            lines.append(
                f"Eng katta shiddat: {fmt_wind(max_gust_row.get('wind_gusts'), units)} "
                f"(taxminan {_time_ref(max_gust_row['time'], now_local)})"
            )
        wind_hazards = [
            h for h in hazards
            if h["hazard_type"] == "wind" and h["end"] > now_local and h["start"] <= now_local + timedelta(hours=24)
        ]
        if wind_hazards:
            lines.append("")
            lines.append("⚠️ Kuchli shamol ogohlantirishi bor: " + _window(wind_hazards[0]["start"], wind_hazards[0]["end"], now_local))
        lines.append("\n<i>ℹ️ Prognoz taxminiy bo‘lishi mumkin.</i>")
        return "\n".join(lines)

    def _temp_answer(
        self, city_name: str, units: str, forecast: dict[str, Any], hazards: list[dict[str, Any]], now_local: datetime
    ) -> str:
        cur = current_row(forecast)
        today = next((d for d in daily_rows(forecast) if d["date"] == now_local.date().isoformat()), None)
        lines = [
            f"<b>🌡 Harorat va kiyim bo‘yicha javob — {esc(city_name)}</b>",
            f"Hozir: <b>{fmt_temp(cur.get('temperature'), units)}</b>, his qilinadi {fmt_temp(cur.get('apparent_temperature'), units)}",
        ]
        if today:
            lines.append(
                f"Bugun: eng yuqori <b>{fmt_temp(today.get('temp_max'), units)}</b>, eng past {fmt_temp(today.get('temp_min'), units)}"
            )
        feels = cur.get("apparent_temperature")
        lines.append("💡 " + _clothing_advice(float(feels) if feels is not None else None))
        upcoming_hazards = [
            h for h in hazards
            if h["hazard_type"] in ("heat", "cold", "freeze") and h["end"] > now_local
            and h["start"] <= now_local + timedelta(hours=24)
        ]
        if upcoming_hazards:
            lines.append("")
            for hazard in upcoming_hazards[:2]:
                lines.append(
                    f"⚠️ {esc(hazard.get('label') or 'Ogohlantirish')}: "
                    f"{_window(hazard['start'], hazard['end'], now_local)}"
                )
        lines.append("\n<i>ℹ️ Prognoz taxminiy bo‘lishi mumkin.</i>")
        return "\n".join(lines)

    def _air_answer(self, city_name: str, units: str, air: dict[str, Any] | None) -> str:
        if not air:
            return (
                f"🌬 <b>Havo sifati — {esc(city_name)}</b>\n\n"
                "Havo sifati ma’lumotlarini hozircha olib bo‘lmadi (API xatosi). "
                "Ma’lumotni o‘ylab topmayman; birozdan so‘ng qayta urinib ko‘ring."
            )
        return format_air_quality(air, city_name, units)

    def _waves_answer(self, city_name: str, units: str, marine: dict[str, Any] | None) -> str:
        cur = (marine or {}).get("current") or {}
        wave_height = cur.get("wave_height")
        if wave_height is None:
            return (
                f"🌊 <b>To‘lqinlar — {esc(city_name)}</b>\n\n"
                "Bu joy uchun to‘lqin ma’lumotlari mavjud emas: shahar quruqlikda joylashgan yoki API to‘lqin "
                "ko‘rsatkichlarini qaytarmadi."
            )
        lines = [
            f"🌊 <b>To‘lqinlar — {esc(city_name)}</b>",
            f"To‘lqin balandligi: <b>{fmt_wave_height(wave_height, units)}</b>",
        ]
        if cur.get("wave_direction") is not None:
            lines.append(f"Yo‘nalish: {esc(wind_direction_label(cur.get('wave_direction')))}")
        if cur.get("wave_period") is not None:
            lines.append(f"Davr: {fmt_num(cur.get('wave_period'), 0)} s")
        lines.append("\n<i>Manba: Open-Meteo Marine API.</i>")
        return "\n".join(lines)

    def _sun_answer(self, city_name: str, forecast: dict[str, Any], now_local: datetime) -> str:
        today = next((d for d in daily_rows(forecast) if d["date"] == now_local.date().isoformat()), None)
        if not today:
            return "ℹ️ Quyosh chiqishi va botishi ma’lumotlari mavjud emas."
        lines = [
            f"🌅 <b>Quyosh chiqishi va botishi — {esc(city_name)}</b>",
            f"🌅 Chiqishi: {format_time(today.get('sunrise'))}",
            f"🌇 Botishi: {format_time(today.get('sunset'))}",
        ]
        seconds = today.get("daylight_seconds")
        if seconds:
            minutes = int(seconds // 60)
            hours, mins = divmod(minutes, 60)
            lines.append(f"⏳ Kunduz davomiyligi: {hours} soat {mins} daqiqa")
        return "\n".join(lines)

    def _greeting_answer(self, city_name: str, units: str, forecast: dict[str, Any], now_local: datetime) -> str:
        lines = ["Assalomu alaykum! Men Meteora AI — ob-havo bo‘yicha yordamchingizman.", ""]
        lines.extend(self._current_lines(forecast, city_name, units, now_local))
        lines.append("")
        lines.append(
            "Mendan so‘rashingiz mumkin: «Ertaga yomg‘ir yog‘adimi?», «Qor yog‘adimi?», "
            "«Nima kiyish kerak?», «Havo sifati qanday?», «Shamol qancha?»"
        )
        lines.append("\n<i>ℹ️ Prognoz taxminiy bo‘lishi mumkin.</i>")
        return "\n".join(lines)

    def _general_answer(
        self,
        city_name: str,
        units: str,
        forecast: dict[str, Any],
        events: list[dict[str, Any]],
        now_local: datetime,
    ) -> str:
        lines = self._current_lines(forecast, city_name, units, now_local)
        upcoming = [e for e in events if e["end"] > now_local][:2]
        if upcoming:
            lines.append("")
            lines.append("<b>Yaqin yog‘ingarchilik signallari:</b>")
            for event in upcoming:
                lines.append(
                    f"• {esc(event.get('label') or 'Yog‘in')}: {_window(event['start'], event['end'], now_local)}, "
                    f"ehtimol {int(event.get('probability') or 0)}%"
                )
        else:
            lines.append("")
            lines.append("Keyingi 72 soatda yomg‘ir yoki qor hodisalari aniqlanmadi.")
        lines.append("")
        lines.append(
            "Mendan aniqroq savollar bering: masalan, «Ertaga yomg‘ir yog‘adimi?», «Qor bormi?», "
            "«Havo sifati qanday?» yoki «Shamol qancha?»"
        )
        lines.append("\n<i>ℹ️ Prognoz taxminiy bo‘lishi mumkin.</i>")
        return "\n".join(lines)
