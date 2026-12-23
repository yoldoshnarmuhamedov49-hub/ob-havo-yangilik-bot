"""Open-Meteo Geocoding va teskari geokodlash xizmati."""
from __future__ import annotations

import logging
from typing import Any

from config import Settings
from services.api_client import ApiClient, ApiError
from utils.constants import UZBEK_CITIES
from utils.helpers import normalize_city_query, to_float

logger = logging.getLogger(__name__)


class GeocodingService:
    def __init__(self, settings: Settings, api: ApiClient) -> None:
        self.settings = settings
        self.api = api

    @staticmethod
    def uzbek_cities() -> list[dict[str, Any]]:
        """O‘zbekiston shaharlari ro‘yxati (tezkor tanlash uchun tayyor koordinatalar)."""
        result = []
        for city in UZBEK_CITIES:
            result.append({
                "name": city["name"],
                "latitude": city["lat"],
                "longitude": city["lon"],
                "country": city["country"],
                "admin1": city["admin1"],
                "timezone": "Asia/Tashkent",
                "source": "local",
            })
        return result

    async def search(self, query: str, count: int = 8) -> list[dict[str, Any]]:
        """Shahar nomini geokodlash. Natijalar keshlanadi va normallashtiriladi."""
        cleaned = normalize_city_query(query)
        if len(cleaned) < 2:
            return []
        # Avval aniq o‘zbek shaharlari ro‘yxatidan tekshiramiz
        lowered = cleaned.lower().replace("‘", "'").replace("’", "'")
        local_matches: list[dict[str, Any]] = []
        for city in self.uzbek_cities():
            normalized = city["name"].lower().replace("‘", "'").replace("’", "'")
            if lowered == normalized or lowered in normalized or normalized.startswith(lowered):
                local_matches.append(city)
        if local_matches:
            return local_matches[:count]
        data = await self.api.get_json(
            "geocoding",
            self.settings.geocoding_api_url,
            params={"name": cleaned, "count": min(max(count, 1), 20), "language": "uz", "format": "json"},
            ttl=30 * 24 * 3600,
            stale_ok=False,
        )
        results: list[dict[str, Any]] = []
        seen: set[tuple[float, float]] = set()
        for city in list(data.get("results") or []):
            lat = to_float(city.get("latitude"))
            lon = to_float(city.get("longitude"))
            if lat is None or lon is None:
                continue
            key = (round(lat, 2), round(lon, 2))
            if key in seen:
                continue
            seen.add(key)
            results.append({
                "name": str(city.get("name") or cleaned).strip(),
                "latitude": lat,
                "longitude": lon,
                "country": str(city.get("country") or city.get("country_name") or "").strip(),
                "admin1": str(city.get("admin1") or city.get("region") or "").strip(),
                "timezone": str(city.get("timezone") or "auto"),
                "source": "geocoding",
            })
            if len(results) >= count:
                break
        return results

    async def reverse(self, latitude: float, longitude: float) -> dict[str, Any]:
        """Koordinatalardan shahar nomini aniqlash. Xato bo‘lsa zaxira nom qaytaradi."""
        fallback = {
            "name": "Tanlangan joylashuv",
            "latitude": float(latitude),
            "longitude": float(longitude),
            "country": "",
            "admin1": "",
            "timezone": "auto",
        }
        try:
            data = await self.api.get_json(
                "geocoding",
                self.settings.reverse_geocoding_url,
                params={
                    "latitude": f"{float(latitude):.4f}",
                    "longitude": f"{float(longitude):.4f}",
                    "localityLanguage": "uz",
                },
                ttl=30 * 24 * 3600,
                stale_ok=True,
            )
            city = data.get("city") or data.get("locality") or data.get("principalSubdivision")
            if not city:
                return fallback
            country = data.get("countryName") or ""
            if country == "Özbekiston":
                country = "O‘zbekiston"
            return {
                "name": str(city).strip(),
                "latitude": float(latitude),
                "longitude": float(longitude),
                "country": str(country).strip(),
                "admin1": str(data.get("principalSubdivision") or "").strip(),
                "timezone": "auto",
            }
        except ApiError as exc:
            logger.warning("Teskari geokodlash xatosi: %s", exc)
            return fallback
