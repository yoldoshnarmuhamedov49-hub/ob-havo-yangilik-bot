# Meteora AI — Ob-havo Telegram Boti

**Meteora AI** — to‘liq o‘zbek tilida (lotin yozuvida) ishlaydigan, ob-havoni doimiy kuzatadigan, yomg‘ir va qorni bir-biridan alohida aniqlaydigan, oldindan ogohlantiradigan, havo sifatini tekshiradigan, yangiliklarni tarjima qilib yuboradigan va sun’iy intellekt bilan suhbatlasha oladigan Telegram bot.

---

## Imkoniyatlar

- **Asosiy menyu (14 ta bo‘lim):**
  - 🌤 Hozirgi ob-havo (harorat, his qilinadigan harorat, holat, namlik, shamol tezligi/yo‘nalishi/shiddati, bosim, bulutlilik, ko‘rinish masofasi, yog‘ingarchilik, quyosh chiqishi/botishi, AQI, dengiz to‘lqinlari)
  - 📅 Bugungi ob-havo (ertalab, kunduz, kechqurun, tun)
  - 🗓 Haftalik prognoz (inline tugmalar bilan **3 / 7 / 14 kunlik** almashish)
  - 📆 14 kunlik prognoz (API qaytargan kunlar soniga qarab)
  - 🌧 Yomg‘ir prognozi (qordan alohida)
  - ❄️ Qor prognozi (faqat API qor kodlari va `snowfall` asosida, harorat bo‘yicha taxmin qilinmaydi)
  - ⚠️ Ob-havo ogohlantirishlari (momaqaldiroq, kuchli shamol, tuman, muzlash, haddan tashqari issiq, juda sovuq, haroratning keskin o‘zgarishi)
  - 🌬 Havo sifati (AQI, PM2.5, PM10, Ozon, NO2, CO — 5 ta toifa)
  - 🌅 Quyosh chiqishi va botishi
  - 📰 Yangiliklar (7 ta turkum: O‘zbekiston, Jahon, Sun’iy intellekt, Texnologiya, Fan, Ob-havo, Sport; RSS + o‘zbek tiliga tarjima + asl manba havolasi)
  - 🤖 Meteora AI (ixtiyoriy Gemini / OpenAI-mos LLM + ichki ob-havo yordamchisi)
  - 📍 Shaharni tanlash (nomini yozish, Telegram joylashuvi / jonli joylashuv, 20 ta O‘zbekiston shahri ro‘yxati)
  - ⚙️ Sozlamalar (shahar almashtirish, °C/°F, har bir ogohlantirishni alohida yoqish/o‘chirish, kunlik/kechki hisobot vaqti, umumiy o‘chirish)
  - ℹ️ Bot haqida
- **Avtomatik kuzatuv:** har 30 daqiqada faol foydalanuvchilar shaharlarini guruhlab tekshiradi (bir xil shahar uchun bitta API so‘rovi).
- **Oldindan ogohlantirish:** 3 soat, 2 soat, 1 soat oldin va boshlanishiga yaqin bosqichlar (takroriy xabar yubormaydi; prognoz sezilarli o‘zgarsa yangilanish yuboradi).
- **Majburiy obuna:** `getChatMember` orqali tekshiriladi; administratorlar tekshiruvdan ozod.
- **Kunlik (07:00) va kechki (20:00) hisobotlar:** har bir foydalanuvchi o‘z vaqtini sozlashi yoki o‘chirishi mumkin.
- **Administrator paneli (`/admin`):** statistika, foydalanuvchilar (qidirish, bloklash, shaxsiy xabar), majburiy obuna kanallari (qo‘shish, tahrirlash, yoqish/o‘chirish, o‘chirish), ommaviy xabar (matn, rasm, video, havola tugmalari, oldindan ko‘rish va tasdiqlash), ob-havo/yomg‘ir/qor/ogohlantirish sozlamalari, yangiliklar boshqaruvi (bo‘limni yoqish/o‘chirish, RSS qo‘shish/tahrirlash/o‘chirish, qo‘lda yuborish), AI boshqaruvi, API holati (kalitlarsiz), rollar va administratorlar, SQLite zaxira nusxa/tiklash, faoliyat jurnali, tizim holati.

---

## O‘rnatish va ishga tushirish

### 1. Virtual muhit yaratish va kutubxonalarni o‘rnatish

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
```

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

### 2. `.env` faylini sozlash

`.env.example` faylidan nusxa olib `.env` yarating va qiymatlarni to‘ldiring:

| O‘zgaruvchi | Tavsif | Standart |
|---|---|---|
| `BOT_TOKEN` | Telegram bot tokeni (@BotFather) | **Majburiy** |
| `ADMIN_ID` | Asosiy administrator Telegram ID raqami (vergul bilan bir nechta bo‘lishi mumkin) | **Majburiy** |
| `DATA_DIR` | SQLite baza, zaxira nusxalar va loglar papkasi | `data` (Render Disk bilan: `/var/data`) |
| `PORT` | Health-check veb-server porti | `8080` |
| `WEB_HOST` | Veb-server manzili | `0.0.0.0` |
| `RENDER_EXTERNAL_URL` | Tashqi Render URL (keepalive uchun) | bo‘sh |
| `KEEPALIVE_ENABLED` | Ichki keepalive vazifasini yoqish (`true`/`false`) | `true` |
| `KEEPALIVE_INTERVAL_SECONDS` | Keepalive oralig‘i (soniya) | `300` |
| `REQUEST_TIMEOUT_SECONDS` | API kutish vaqti (soniya) | `20` |
| `DEFAULT_TIMEZONE` | Standart vaqt mintaqasi | `Asia/Tashkent` |
| `LOG_LEVEL` | Log darajasi (`DEBUG`, `INFO`, `WARNING`, `ERROR`) | `INFO` |
| `AI_API_KEY` | Ixtiyoriy Gemini / OpenAI-mos API kaliti | bo‘sh (ichki yordamchi ishlaydi) |
| `AI_BASE_URL` | AI API manzili | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `AI_MODEL` | AI modeli | `gemini-2.5-flash` |
| `AI_PROVIDER` | AI provayderi | `openai` |

### 3. Botni ishga tushirish

```powershell
.\.venv\Scripts\python.exe main.py
```

---

## Testlarni ishga tushirish

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
```

---

## 24/7 hosting (Render)

1. Loyihani GitHub repository ga yuklang (`.env` va `data/` avtomatik `.gitignore` orqali chiqarib tashlangan).
2. Render da **New > Blueprint** orqali `render.yaml` ni ulang (yoki **Web Service** yarating):
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python main.py`
   - Health Check Path: `/health`
3. Render Dashboard > **Environment** bo‘limida `BOT_TOKEN` va `ADMIN_ID` (ixtiyoriy ravishda `AI_API_KEY`) ni kiriting.
4. **Ma’lumotlar bazasini saqlash:** Render `free` tarifida disk vaqtinchalik (ephemeral) bo‘ladi — qayta deploy bo‘lganda `data/` tozalanadi. Doimiy saqlash uchun pullik tarifda Render Disk ulab, `DATA_DIR=/var/data` qiling.
5. **Keepalive:** GitHub Actions ish oqimi (`.github/workflows/keepalive.yml`) repository **Variables** bo‘limida `HEALTH_URL` (`https://<xizmat-nomi>.onrender.com/health`) belgilanganda har 5 daqiqada botni tekshirib turadi.
6. **Zaxira nusxalar va loglar:** SQLite avtomatik zaxira nusxalari `data/backups/` ichida (`auto_*.sqlite`, oxirgi 7 tasi saqlanadi), loglar `data/logs/` ichida yoziladi. Maxfiy token va API kalitlari loglarda avtomatik yashiriladi.

---

## Xavfsizlik

- `BOT_TOKEN` va `AI_API_KEY` faqat `.env` yoki hosting environment variables da saqlanadi.
- `.env` faylini hech qachon GitHub ga yuklamang.
- Agar bot tokeni chat yoki ochiq joyda ko‘rsatilgan bo‘lsa, `@BotFather` orqali `/revoke` qilib yangilang.
- Barcha SQL so‘rovlar parametrlar orqali bajariladi, barcha administrator amallari ID va rol bo‘yicha tekshiriladi hamda audit jurnaliga yoziladi.
- `GET /health` va `GET /` javoblarida maxfiy ma’lumotlar chiqarilmaydi.

---

## Eslatma

Ob-havo prognozlari Open-Meteo API ma’lumotlariga asoslanadi va taxminiy xarakterga ega (100% kafolat bermaydi).
