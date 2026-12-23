-- Meteora AI — boshlang'ich ma'lumotlar bazasi sxemasi (SQLite)

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    language_code TEXT DEFAULT 'uz',
    is_blocked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_seen_at TEXT
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    units TEXT NOT NULL DEFAULT 'metric' CHECK (units IN ('metric', 'imperial')),
    notify_enabled INTEGER NOT NULL DEFAULT 1,
    rain_alerts INTEGER NOT NULL DEFAULT 1,
    snow_alerts INTEGER NOT NULL DEFAULT 1,
    mixed_alerts INTEGER NOT NULL DEFAULT 1,
    thunderstorm_alerts INTEGER NOT NULL DEFAULT 1,
    wind_alerts INTEGER NOT NULL DEFAULT 1,
    fog_alerts INTEGER NOT NULL DEFAULT 1,
    freeze_alerts INTEGER NOT NULL DEFAULT 1,
    heat_alerts INTEGER NOT NULL DEFAULT 1,
    cold_alerts INTEGER NOT NULL DEFAULT 1,
    air_quality_alerts INTEGER NOT NULL DEFAULT 1,
    daily_report INTEGER NOT NULL DEFAULT 1,
    evening_report INTEGER NOT NULL DEFAULT 1,
    daily_time TEXT NOT NULL DEFAULT '07:00',
    evening_time TEXT NOT NULL DEFAULT '20:00',
    news_alerts INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_locations (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    city_name TEXT NOT NULL,
    country TEXT,
    admin1 TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Tashkent',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS required_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    username TEXT,
    invite_link TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    added_by INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    channel_id INTEGER NOT NULL REFERENCES required_channels(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    checked_at TEXT,
    joined_at TEXT,
    PRIMARY KEY (user_id, channel_id)
);

CREATE TABLE IF NOT EXISTS weather_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS precipitation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    city_key TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('rain', 'snow', 'mixed', 'freezing_rain', 'unknown')),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    probability INTEGER,
    expected_amount REAL,
    amount_unit TEXT,
    last_checked_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT 'open-meteo',
    metadata TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_precip_events_city_active ON precipitation_events(city_key, active, start_time);
CREATE INDEX IF NOT EXISTS idx_precip_events_type ON precipitation_events(event_type, start_time);

CREATE TABLE IF NOT EXISTS precipitation_alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES precipitation_events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    stage TEXT NOT NULL,
    fingerprint TEXT,
    sent_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_precip_alert_log_event_user ON precipitation_alert_log(event_id, user_id, stage);

CREATE TABLE IF NOT EXISTS weather_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    city_key TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    event_key TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'now',
    severity TEXT,
    title TEXT,
    message TEXT,
    sent_at TEXT NOT NULL,
    expires_at TEXT,
    metadata TEXT
);
CREATE INDEX IF NOT EXISTS idx_weather_alerts_dedupe ON weather_alerts(user_id, alert_type, event_key);
CREATE INDEX IF NOT EXISTS idx_weather_alerts_sent ON weather_alerts(sent_at);

CREATE TABLE IF NOT EXISTS daily_reports (
    user_id INTEGER NOT NULL,
    report_date TEXT NOT NULL,
    sent_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    PRIMARY KEY (user_id, report_date)
);

CREATE TABLE IF NOT EXISTS evening_reports (
    user_id INTEGER NOT NULL,
    report_date TEXT NOT NULL,
    sent_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    PRIMARY KEY (user_id, report_date)
);

CREATE TABLE IF NOT EXISTS news_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'uzbekistan',
    language TEXT NOT NULL DEFAULT 'en',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS news_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER REFERENCES news_sources(id) ON DELETE SET NULL,
    guid TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    summary TEXT,
    link TEXT,
    published_at TEXT,
    category TEXT,
    language TEXT,
    translated_title TEXT,
    translated_summary TEXT,
    translated_lang TEXT,
    fetched_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_items_category ON news_items(category, published_at);
CREATE INDEX IF NOT EXISTS idx_news_items_fetched ON news_items(fetched_at);

CREATE TABLE IF NOT EXISTS news_deliveries (
    news_id INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (news_id, user_id)
);

CREATE TABLE IF NOT EXISTS admin_roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name_uz TEXT NOT NULL,
    permissions TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admins (
    user_id INTEGER PRIMARY KEY,
    role_id INTEGER NOT NULL REFERENCES admin_roles(id),
    added_by INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_logs_created ON admin_logs(created_at);

CREATE TABLE IF NOT EXISTS broadcasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    text TEXT,
    media_file_id TEXT,
    buttons TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    sent_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS api_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,
    endpoint TEXT,
    method TEXT,
    status_code INTEGER,
    success INTEGER NOT NULL,
    duration_ms INTEGER,
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_logs_service_created ON api_logs(service, created_at);

CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);

CREATE TABLE IF NOT EXISTS ai_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 1,
    provider TEXT NOT NULL DEFAULT 'openai',
    base_url TEXT,
    model TEXT,
    system_prompt TEXT,
    max_requests_per_day INTEGER NOT NULL DEFAULT 20,
    temperature REAL NOT NULL DEFAULT 0.3,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);

CREATE TABLE IF NOT EXISTS ai_usage (
    user_id INTEGER NOT NULL,
    usage_date TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, usage_date)
);
