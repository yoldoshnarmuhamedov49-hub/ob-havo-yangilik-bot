"""Meteora AI uchun barcha doimiy qiymatlar va o‘zbekcha matnlar."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# ASOSIY MENYU
# ---------------------------------------------------------------------------
BTN_WEATHER_NOW = "🌤 Hozirgi ob-havo"
BTN_TODAY = "📅 Bugungi ob-havo"
BTN_WEEKLY = "🗓 Haftalik prognoz"
BTN_DAYS14 = "📆 14 kunlik prognoz"
BTN_RAIN = "🌧 Yomg‘ir prognozi"
BTN_SNOW = "❄️ Qor prognozi"
BTN_ALERTS = "⚠️ Ob-havo ogohlantirishlari"
BTN_AIR = "🌬 Havo sifati"
BTN_SUN = "🌅 Quyosh chiqishi va botishi"
BTN_NEWS = "📰 Yangiliklar"
BTN_AI = "🤖 Meteora AI"
BTN_CITY = "📍 Shaharni tanlash"
BTN_SETTINGS = "⚙️ Sozlamalar"
BTN_ABOUT = "ℹ️ Bot haqida"
BTN_ADMIN = "🛠 Administrator paneli"
BTN_CANCEL = "❌ Bekor qilish"
BTN_BACK = "⬅️ Orqaga"
BTN_HOME = "🏠 Asosiy menyu"

MAIN_MENU_BUTTONS: tuple[str, ...] = (
    BTN_WEATHER_NOW, BTN_TODAY, BTN_WEEKLY, BTN_DAYS14, BTN_RAIN, BTN_SNOW,
    BTN_ALERTS, BTN_AIR, BTN_SUN, BTN_NEWS, BTN_AI, BTN_CITY, BTN_SETTINGS,
    BTN_ABOUT,
)
ALL_MENU_TEXTS: frozenset[str] = frozenset(MAIN_MENU_BUTTONS + (BTN_ADMIN, BTN_HOME, BTN_BACK))

CALLBACK_CANCEL = "cancel:all"

# ---------------------------------------------------------------------------
# SHAHARLAR
# ---------------------------------------------------------------------------
UZBEK_CITIES: list[dict[str, Any]] = [
    {"name": "Toshkent", "lat": 41.2646, "lon": 69.2163, "country": "O‘zbekiston", "admin1": "Toshkent shahri"},
    {"name": "Samarqand", "lat": 39.6542, "lon": 66.9597, "country": "O‘zbekiston", "admin1": "Samarqand viloyati"},
    {"name": "Buxoro", "lat": 39.7747, "lon": 64.4286, "country": "O‘zbekiston", "admin1": "Buxoro viloyati"},
    {"name": "Andijon", "lat": 40.7821, "lon": 72.3442, "country": "O‘zbekiston", "admin1": "Andijon viloyati"},
    {"name": "Namangan", "lat": 40.9983, "lon": 71.6726, "country": "O‘zbekiston", "admin1": "Namangan viloyati"},
    {"name": "Farg‘ona", "lat": 40.3864, "lon": 71.7864, "country": "O‘zbekiston", "admin1": "Farg‘ona viloyati"},
    {"name": "Qarshi", "lat": 38.8606, "lon": 65.7891, "country": "O‘zbekiston", "admin1": "Qashqadaryo viloyati"},
    {"name": "Termiz", "lat": 37.2242, "lon": 67.2783, "country": "O‘zbekiston", "admin1": "Surxondaryo viloyati"},
    {"name": "Nukus", "lat": 42.4531, "lon": 59.6103, "country": "O‘zbekiston", "admin1": "Qoraqalpog‘iston"},
    {"name": "Urganch", "lat": 41.5500, "lon": 60.6333, "country": "O‘zbekiston", "admin1": "Xorazm viloyati"},
    {"name": "Jizzax", "lat": 40.1158, "lon": 67.8422, "country": "O‘zbekiston", "admin1": "Jizzax viloyati"},
    {"name": "Guliston", "lat": 40.4897, "lon": 68.7842, "country": "O‘zbekiston", "admin1": "Sirdaryo viloyati"},
    {"name": "Navoiy", "lat": 40.0844, "lon": 65.3792, "country": "O‘zbekiston", "admin1": "Navoiy viloyati"},
    {"name": "Qo‘qon", "lat": 40.5286, "lon": 70.9425, "country": "O‘zbekiston", "admin1": "Farg‘ona viloyati"},
    {"name": "Chirchiq", "lat": 41.4689, "lon": 69.5822, "country": "O‘zbekiston", "admin1": "Toshkent viloyati"},
    {"name": "Angren", "lat": 41.0167, "lon": 70.1436, "country": "O‘zbekiston", "admin1": "Toshkent viloyati"},
    {"name": "Olmaliq", "lat": 40.8447, "lon": 69.5983, "country": "O‘zbekiston", "admin1": "Toshkent viloyati"},
    {"name": "Bekobod", "lat": 40.2208, "lon": 69.2697, "country": "O‘zbekiston", "admin1": "Toshkent viloyati"},
    {"name": "Denov", "lat": 38.2678, "lon": 67.8986, "country": "O‘zbekiston", "admin1": "Surxondaryo viloyati"},
    {"name": "Shahrisabz", "lat": 39.0578, "lon": 66.8342, "country": "O‘zbekiston", "admin1": "Qashqadaryo viloyati"},
]
UZBEK_CITY_NAMES: tuple[str, ...] = tuple(c["name"] for c in UZBEK_CITIES)

# ---------------------------------------------------------------------------
# WMO OB-HAVO KODLARI
# ---------------------------------------------------------------------------
# code: (tavsif, kunduzgi emoji, tungi emoji)
WMO_INFO: dict[int, tuple[str, str, str]] = {
    0: ("Musaffo osmon", "☀️", "🌙"),
    1: ("Asosan musaffo", "🌤", "🌙"),
    2: ("Qisman bulutli", "⛅", "☁️"),
    3: ("Bulutli", "☁️", "☁️"),
    45: ("Tuman", "🌫", "🌫"),
    48: ("Muzli tuman", "🌫", "🌫"),
    51: ("Mayda yomg‘ir", "🌦", "🌦"),
    53: ("Mayda yomg‘ir", "🌦", "🌦"),
    55: ("Kuchli mayda yomg‘ir", "🌧", "🌧"),
    56: ("Muzli mayda yomg‘ir", "🌧", "🌧"),
    57: ("Muzli mayda yomg‘ir", "🌧", "🌧"),
    61: ("Kichik yomg‘ir", "🌧", "🌧"),
    63: ("Yomg‘ir", "🌧", "🌧"),
    65: ("Kuchli yomg‘ir", "🌧", "🌧"),
    66: ("Muzli yomg‘ir", "🌧", "🌧"),
    67: ("Kuchli muzli yomg‘ir", "🌧", "🌧"),
    71: ("Kichik qor", "🌨", "🌨"),
    73: ("Qor", "❄️", "❄️"),
    75: ("Kuchli qor", "❄️", "❄️"),
    77: ("Qor donalari", "🌨", "🌨"),
    80: ("Kichik yomg‘ir yog‘ishi", "🌦", "🌦"),
    81: ("Yomg‘ir yog‘ishi", "🌧", "🌧"),
    82: ("Kuchli yomg‘ir yog‘ishi", "⛈", "🌧"),
    85: ("Kichik qor yog‘ishi", "🌨", "🌨"),
    86: ("Kuchli qor yog‘ishi", "❄️", "❄️"),
    95: ("Momaqaldiroq", "⛈", "⛈"),
    96: ("Momaqaldiroq va do‘l", "⛈", "⛈"),
    99: ("Kuchli momaqaldiroq va do‘l", "⛈", "⛈"),
}
UNKNOWN_WEATHER = ("Ob-havo holati noma’lum", "🌡", "🌡")

RAIN_CODES = {51, 53, 55, 61, 63, 65, 80, 81, 82}
DRIZZLE_CODES = {51, 53, 55}
SHOWER_CODES = {80, 81, 82}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
SNOW_SHOWER_CODES = {85, 86}
FREEZING_CODES = {56, 57, 66, 67}
THUNDER_CODES = {95, 96, 99}
FOG_CODES = {45, 48}

WIND_DIRECTIONS_UZ = ("Shimol", "Shimoli-sharq", "Sharq", "Janubi-sharq", "Janub", "Janubi-g‘arb", "G‘arb", "Shimoli-g‘arb")

# ---------------------------------------------------------------------------
# YOG‘INGARCHILIK TURLARI
# ---------------------------------------------------------------------------
EVENT_TYPE_LABELS: dict[str, str] = {
    "rain": "Yomg‘ir",
    "snow": "Qor",
    "mixed": "Aralash yog‘ingarchilik",
    "freezing_rain": "Muzli yog‘ingarchilik",
    "unknown": "Yog‘ingarchilik turi aniq emas",
}
EVENT_TYPES = tuple(EVENT_TYPE_LABELS.keys())

PRECIP_KINDS: dict[str, dict[str, str]] = {
    "drizzle": {
        "label": "Mayda yomg‘ir",
        "heading": "🌦 MAYDA YOMG‘IR OGOHLANTIRISHI",
        "advice": "Yengil soyabon olib yurish kifoya, kiyim biroz nam bo‘lishi mumkin.",
    },
    "rain": {
        "label": "Yomg‘ir",
        "heading": "🌧️ YOMG‘IR OGOHLANTIRISHI",
        "advice": "Tashqariga chiqishda soyabon olib yurish foydali bo‘lishi mumkin.",
    },
    "heavy_rain": {
        "label": "Kuchli yomg‘ir",
        "heading": "⛈ KUCHLI YOMG‘IR OGOHLANTIRISHI",
        "advice": "Imkon qadar tashqariga chiqishni kechiktiring, suv o‘tkazmaydigan kiyim va soyabondan foydalaning.",
    },
    "showers": {
        "label": "Yomg‘ir yog‘ishi",
        "heading": "🌦 YOMG‘IR YOG‘ISHI OGOHLANTIRISHI",
        "advice": "Qisqa muddatli yomg‘irga tayyor bo‘ling, soyabon olib yuring.",
    },
    "heavy_showers": {
        "label": "Kuchli jala",
        "heading": "⛈ KUCHLI JALA OGOHLANTIRISHI",
        "advice": "Kuchli jala va shamol ehtimoli bor, ochiq maydonda ehtiyot bo‘ling.",
    },
    "snow": {
        "label": "Qor",
        "heading": "❄️ QOR OGOHLANTIRISHI",
        "advice": "Issiq kiyining, yo‘lda ehtiyotkorlik bilan harakatlaning.",
    },
    "heavy_snow": {
        "label": "Kuchli qor",
        "heading": "🌨 KUCHLI QOR OGOHLANTIRISHI",
        "advice": "Sayohatni iloji boricha kechiktiring, issiq kiyim va ehtiyot choralarini ko‘ring.",
    },
    "snow_showers": {
        "label": "Qor yog‘ishi",
        "heading": "🌨 QOR YOG‘ISHI OGOHLANTIRISHI",
        "advice": "Qisqa muddatli qor yog‘ishiga tayyor bo‘ling, issiq kiyining.",
    },
    "mixed": {
        "label": "Aralash yog‘ingarchilik (yomg‘ir va qor)",
        "heading": "🌧️❄️ ARALASH YOG‘INGARCHILIK OGOHLANTIRISHI",
        "advice": "Soyabon va issiq kiyim kerak bo‘ladi, yo‘llar sirpanchiq bo‘lishi mumkin.",
    },
    "freezing_rain": {
        "label": "Muzli yog‘ingarchilik",
        "heading": "🧊 MUZLI YOG‘INGARCHILIK OGOHLANTIRISHI",
        "advice": "Yo‘l va piyodalar yo‘laklari muzlashi mumkin, ehtiyotkorlik bilan harakatlaning.",
    },
    "unknown": {
        "label": "Yog‘ingarchilik turi aniq emas",
        "heading": "🌫 YOG‘INGARCHILIK OGOHLANTIRISHI",
        "advice": "Yog‘ingarchilik turi API ma’lumotlaridan aniqlanmadi, ehtiyot bo‘ling.",
    },
}

KIND_TO_EVENT_TYPE: dict[str, str] = {
    "drizzle": "rain", "rain": "rain", "heavy_rain": "rain", "showers": "rain", "heavy_showers": "rain",
    "snow": "snow", "heavy_snow": "snow", "snow_showers": "snow",
    "mixed": "mixed", "freezing_rain": "freezing_rain", "unknown": "unknown",
}

# ---------------------------------------------------------------------------
# HAVO SIFATI (AQSh AQI)
# ---------------------------------------------------------------------------
AQI_CATEGORIES: tuple[tuple[int, str, str, str], ...] = (
    (50, "🟢", "Yaxshi", "Havo toza, tashqarida vaqt o‘tkazish uchun qulay."),
    (100, "🟡", "O‘rtacha", "Havo sifati qoniqarli, sezgir odamlar uzoq vaqt ochiq havoda ehtiyot bo‘lishi mumkin."),
    (150, "🟠", "Nozik guruhlar uchun zararli", "Bolalar, keksalar va nafas yo‘llari kasalligi borlar ochiq havoda kamroq bo‘lsin."),
    (200, "🔴", "Zararli", "Tashqarida uzoq turmang, niqob taqish va derazalarni yopish tavsiya etiladi."),
    (10_000, "🟣", "Juda zararli", "Ochiq havoga chiqishdan iloji boricha saqlaning, xonani toza havo bilan ta’minlang."),
)

# ---------------------------------------------------------------------------
# BOSHQA XAVFLI HODISALAR
# ---------------------------------------------------------------------------
HAZARD_META: dict[str, dict[str, str]] = {
    "thunderstorm": {"label": "Momaqaldiroq", "heading": "⛈ MOMAQALDIROQ OGOHLANTIRISHI", "emoji": "⛈"},
    "wind": {"label": "Kuchli shamol", "heading": "💨 KUCHLI SHAMOL OGOHLANTIRISHI", "emoji": "💨"},
    "fog": {"label": "Tuman", "heading": "🌫 TUMAN OGOHLANTIRISHI", "emoji": "🌫"},
    "freeze": {"label": "Muzlash xavfi", "heading": "🧊 MUZLASH XAVFI OGOHLANTIRISHI", "emoji": "🧊"},
    "heat": {"label": "Haddan tashqari issiq", "heading": "🌡 HADDAN TASHQARI ISSIQ OGOHLANTIRISHI", "emoji": "🌡"},
    "cold": {"label": "Juda sovuq", "heading": "🥶 JUDA SOVUQ OGOHLANTIRISHI", "emoji": "🥶"},
    "temp_change": {"label": "Haroratning keskin o‘zgarishi", "heading": "🌡 HARORATNING KESKIN O‘ZGARISHI", "emoji": "🌡"},
}

# ---------------------------------------------------------------------------
# RUXSATLAR VA ROLLAR
# ---------------------------------------------------------------------------
PERM_STATS = "stats"
PERM_USERS = "users"
PERM_CHANNELS = "channels"
PERM_BROADCAST = "broadcast"
PERM_WEATHER = "weather"
PERM_ALERTS = "alerts"
PERM_NEWS = "news"
PERM_AI = "ai"
PERM_API = "api"
PERM_ADMINS = "admins"
PERM_DATABASE = "database"
PERM_LOGS = "logs"
PERM_SETTINGS = "settings"
PERM_SYSTEM = "system"

ALL_PERMISSIONS: tuple[str, ...] = (
    PERM_STATS, PERM_USERS, PERM_CHANNELS, PERM_BROADCAST, PERM_WEATHER, PERM_ALERTS,
    PERM_NEWS, PERM_AI, PERM_API, PERM_ADMINS, PERM_DATABASE, PERM_LOGS, PERM_SETTINGS, PERM_SYSTEM,
)
ROLE_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {"code": "owner", "name_uz": "Asosiy administrator", "permissions": ["*"]},
    {
        "code": "super_admin", "name_uz": "Bosh administrator",
        "permissions": [
            PERM_STATS, PERM_USERS, PERM_CHANNELS, PERM_BROADCAST, PERM_WEATHER, PERM_ALERTS,
            PERM_NEWS, PERM_AI, PERM_API, PERM_ADMINS, PERM_DATABASE, PERM_LOGS, PERM_SETTINGS, PERM_SYSTEM,
        ],
    },
    {"code": "moderator", "name_uz": "Moderator", "permissions": [PERM_STATS, PERM_USERS, PERM_BROADCAST, PERM_LOGS]},
    {"code": "news_admin", "name_uz": "Yangiliklar administratori", "permissions": [PERM_STATS, PERM_NEWS, PERM_LOGS]},
    {
        "code": "tech_admin", "name_uz": "Texnik administrator",
        "permissions": [PERM_STATS, PERM_API, PERM_DATABASE, PERM_SYSTEM, PERM_LOGS, PERM_WEATHER, PERM_ALERTS, PERM_SETTINGS],
    },
)
ROLE_BY_CODE: dict[str, dict[str, Any]] = {r["code"]: r for r in ROLE_DEFINITIONS}
ASSIGNABLE_ROLE_CODES: tuple[str, ...] = ("super_admin", "moderator", "news_admin", "tech_admin")

# ---------------------------------------------------------------------------
# SOZLAMALAR
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SettingSpec:
    key: str
    label: str
    kind: str  # int | float | bool | time | csv_int
    default: Any
    section: str
    min_value: float | None = None
    max_value: float | None = None
    hint: str = ""


SECTION_TITLES: dict[str, str] = {
    "weather": "🌦 Ob-havo boshqaruvi",
    "rain": "🌧 Yomg‘ir boshqaruvi",
    "snow": "❄️ Qor boshqaruvi",
    "alerts": "⚠️ Ogohlantirishlar boshqaruvi",
    "news": "📰 Yangiliklar boshqaruvi",
}

BOT_SETTING_SPECS: tuple[SettingSpec, ...] = (
    # Ob-havo boshqaruvi
    SettingSpec("monitor_interval_minutes", "Tekshiruv oralig‘i (daqiqa)", "int", 30, "weather", 5, 720),
    SettingSpec("daily_default_time", "Kunlik hisobot standart vaqti", "time", "07:00", "weather"),
    SettingSpec("evening_default_time", "Kechki hisobot standart vaqti", "time", "20:00", "weather"),
    SettingSpec("temp_change_threshold_c", "Harorat keskin o‘zgarishi chegarasi (°C / 3 soat)", "float", 8.0, "weather", 2, 25),
    SettingSpec("heat_threshold_c", "Haddan tashqari issiq chegarasi (°C)", "float", 38.0, "weather", 30, 55),
    SettingSpec("cold_threshold_c", "Juda sovuq chegarasi (°C)", "float", -15.0, "weather", -55, -5),
    SettingSpec("wind_alert_threshold_kmh", "Kuchli shamol chegarasi (km/soat)", "float", 45.0, "weather", 20, 150),
    SettingSpec("wind_gust_threshold_kmh", "Shamol shiddati chegarasi (km/soat)", "float", 60.0, "weather", 30, 200),
    SettingSpec("air_quality_alert_enabled", "Havo sifati ogohlantirishlari", "bool", 1, "weather"),
    SettingSpec("air_quality_aqi_threshold", "Havo sifati AQI chegarasi", "int", 151, "weather", 51, 500),
    # Yomg‘ir boshqaruvi
    SettingSpec("rain_alert_enabled", "Yomg‘ir ogohlantirishlari", "bool", 1, "rain"),
    SettingSpec("rain_probability_threshold", "Yomg‘ir ehtimoli chegarasi (%)", "int", 50, "rain", 20, 100),
    SettingSpec("rain_amount_threshold", "Yomg‘ir miqdori chegarasi (mm/soat)", "float", 0.1, "rain", 0, 20),
    SettingSpec("heavy_rain_threshold_mm", "Kuchli yomg‘ir chegarasi (mm/soat)", "float", 7.5, "rain", 1, 50),
    # Qor boshqaruvi
    SettingSpec("snow_alert_enabled", "Qor ogohlantirishlari", "bool", 1, "snow"),
    SettingSpec("snow_probability_threshold", "Qor ehtimoli chegarasi (%)", "int", 45, "snow", 20, 100),
    SettingSpec("snow_amount_threshold", "Qor miqdori chegarasi (cm/soat)", "float", 0.1, "snow", 0, 20),
    SettingSpec("heavy_snow_threshold_cm", "Kuchli qor chegarasi (cm/soat)", "float", 3.0, "snow", 0.5, 50),
    # Ogohlantirishlar
    SettingSpec("mixed_alert_enabled", "Aralash yog‘ingarchilik ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("lead_times_minutes", "Oldindan ogohlantirish muddatlari (daqiqa, vergul bilan)", "csv_int", "180,120,60,0", "alerts", 0, 1440),
    SettingSpec("repeat_cooldown_minutes", "Takroriy/yangilangan xabarlar orasidagi vaqt (daqiqa)", "int", 90, "alerts", 5, 1440),
    SettingSpec("update_significant_minutes", "Sezilarli vaqt o‘zgarishi (daqiqa)", "int", 30, "alerts", 5, 360),
    SettingSpec("update_significant_amount", "Sezilarli miqdor o‘zgarishi (mm yoki cm)", "float", 1.0, "alerts", 0.1, 100),
    SettingSpec("update_significant_probability", "Sezilarli ehtimol o‘zgarishi (%)", "int", 25, "alerts", 5, 100),
    SettingSpec("thunderstorm_alert_enabled", "Momaqaldiroq ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("wind_alert_enabled", "Kuchli shamol ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("fog_alert_enabled", "Tuman ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("fog_visibility_threshold_m", "Tuman ko‘rinish chegarasi (metr)", "int", 1000, "alerts", 50, 10000),
    SettingSpec("freeze_alert_enabled", "Muzlash xavfi ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("freeze_temp_threshold_c", "Muzlash harorat chegarasi (°C)", "float", 0.0, "alerts", -10, 5),
    SettingSpec("heat_alert_enabled", "Haddan tashqari issiq ogohlantirishlari", "bool", 1, "alerts"),
    SettingSpec("cold_alert_enabled", "Juda sovuq ogohlantirishlari", "bool", 1, "alerts"),
    # Yangiliklar boshqaruvi
    SettingSpec("news_enabled", "Yangiliklar bo‘limi", "bool", 1, "news"),
)
SETTING_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in BOT_SETTING_SPECS}
DEFAULT_BOT_SETTINGS: dict[str, str] = {s.key: str(s.default) for s in BOT_SETTING_SPECS}


def specs_for_section(section: str) -> list[SettingSpec]:
    return [s for s in BOT_SETTING_SPECS if s.section == section]


def parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# FOYDALANUVCHI SOZLAMALARI
# ---------------------------------------------------------------------------
USER_SETTING_TOGGLES: tuple[tuple[str, str], ...] = (
    ("notify_enabled", "🔔 Bildirishnomalar (umumiy)"),
    ("rain_alerts", "🌧 Yomg‘ir ogohlantirishi"),
    ("snow_alerts", "❄️ Qor ogohlantirishi"),
    ("mixed_alerts", "🌧❄️ Aralash yog‘ingarchilik"),
    ("thunderstorm_alerts", "⛈ Momaqaldiroq"),
    ("wind_alerts", "💨 Kuchli shamol"),
    ("fog_alerts", "🌫 Tuman"),
    ("freeze_alerts", "🧊 Muzlash"),
    ("heat_alerts", "🌡 Haddan tashqari issiq"),
    ("cold_alerts", "🥶 Juda sovuq"),
    ("air_quality_alerts", "🌬 Havo sifati"),
    ("daily_report", "🌅 Kunlik hisobot"),
    ("evening_report", "🌙 Kechki hisobot"),
    ("news_alerts", "📰 Yangiliklar"),
)
USER_TOGGLE_LABELS: dict[str, str] = dict(USER_SETTING_TOGGLES)
USER_BOOL_SETTINGS: frozenset[str] = frozenset(
    [k for k, _ in USER_SETTING_TOGGLES]
    + ["daily_report", "evening_report"]
)

DEFAULT_USER_SETTINGS: dict[str, Any] = {
    "units": "metric",
    "notify_enabled": 1,
    "rain_alerts": 1,
    "snow_alerts": 1,
    "mixed_alerts": 1,
    "thunderstorm_alerts": 1,
    "wind_alerts": 1,
    "fog_alerts": 1,
    "freeze_alerts": 1,
    "heat_alerts": 1,
    "cold_alerts": 1,
    "air_quality_alerts": 1,
    "daily_report": 1,
    "evening_report": 1,
    "daily_time": "07:00",
    "evening_time": "20:00",
    "news_alerts": 0,
}

# ---------------------------------------------------------------------------
# YANGILIKLAR
# ---------------------------------------------------------------------------
NEWS_CATEGORIES: dict[str, str] = {
    "uzbekistan": "🇺🇿 O‘zbekiston",
    "world": "🌍 Jahon",
    "ai": "🤖 Sun’iy intellekt",
    "tech": "💻 Texnologiya",
    "science": "🔬 Fan",
    "weather": "🌦 Ob-havo",
    "sport": "⚽ Sport",
}
DEFAULT_NEWS_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    ("Gazeta.uz", "https://www.gazeta.uz/ru/rss/", "uzbekistan", "ru"),
    ("Daryo.uz", "https://daryo.uz/rss", "uzbekistan", "uz"),
    ("Google News — O‘zbekiston", "https://news.google.com/rss/search?q=O%27zbekiston&hl=uz&gl=UZ&ceid=UZ:uz", "uzbekistan", "uz"),
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "world", "en"),
    ("Google News — Sun’iy intellekt", "https://news.google.com/rss/search?q=artificial+intelligence&hl=en-US&gl=US&ceid=US:en", "ai", "en"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/", "ai", "en"),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml", "tech", "en"),
    ("The Verge", "https://www.theverge.com/rss/index.xml", "tech", "en"),
    ("ScienceDaily", "https://www.sciencedaily.com/rss/top/science.xml", "science", "en"),
    ("NASA", "https://www.nasa.gov/feed/", "science", "en"),
    ("Google News — Ob-havo", "https://news.google.com/rss/search?q=ob-havo+O%27zbekiston&hl=uz&gl=UZ&ceid=UZ:uz", "weather", "uz"),
    ("UN News — Iqlim", "https://news.un.org/feed/subscribe/en/news/topic/climate-change/feed/rss.xml", "weather", "en"),
    ("BBC Sport", "https://feeds.bbci.co.uk/sport/rss.xml", "sport", "en"),
)

# ---------------------------------------------------------------------------
# TAVSIYALAR
# ---------------------------------------------------------------------------
AI_DEFAULT_SYSTEM_PROMPT = (
    "Siz Meteora AI — ob-havo bo‘yicha professional yordamchisiz. Faqat o‘zbek tilida, lotin yozuvida, "
    "aniq va qisqa javob bering. Sizga berilgan haqiqiy API ma’lumotlaridan foydalaning, ularda yo‘q "
    "ma’lumotni o‘ylab topmang. Yomg‘ir va qorni bir-biridan aniq ajrating. Prognoz taxminiy ekanini, "
    "100% kafolat emasligini eslatib o‘ting. Agar ma’lumot yetarli bo‘lmasa yoki API ishlamagan bo‘lsa, "
    "buni ochiq ayting."
)
AI_DEFAULT_MAX_REQUESTS_PER_DAY = 20

FOOTER_DISCLAIMER = "Prognoz taxminiy bo‘lishi mumkin."
