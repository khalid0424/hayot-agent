"""Конфигурация и общие константы для бота Шохины (русская версия)."""
import os
import datetime as _dt
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# --- Secrets / core ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_CHAT_ID = os.getenv("OWNER_CHAT_ID", "").strip()

# --- AI провайдер (универсально: OpenAI / OpenRouter / Gemini) ---
# Все три провайдера работают через OpenAI-совместимый API, поэтому используется
# один клиент `openai` с разным base_url. Ключ и модель можно менять прямо в боте.
AI_PROVIDER = os.getenv("AI_PROVIDER", "openai").strip().lower()  # openai|openrouter|gemini
# Ключ нового формата; для совместимости откатываемся на старый OPENAI_API_KEY.
AI_API_KEY = (os.getenv("AI_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")).strip()
# Модель; для совместимости откатываемся на старый OPENAI_MODEL.
AI_MODEL = (os.getenv("AI_MODEL", "") or os.getenv("OPENAI_MODEL", "") or "gpt-4o").strip()

# Базовые URL для каждого провайдера (OpenAI-совместимые эндпоинты).
PROVIDER_BASE_URLS = {
    "openai": None,  # дефолтный эндпоинт openai
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}

# Старые имена оставляем как алиасы — на случай, если их кто-то импортирует.
OPENAI_API_KEY = AI_API_KEY
OPENAI_MODEL = AI_MODEL

# --- Имена (для персоны ИИ) ---
OWNER_NAME = os.getenv("OWNER_NAME", "Шохина").strip()      # хозяйка бота
CREATOR_NAME = os.getenv("CREATOR_NAME", "Холид").strip()   # кто создал бот

# --- Time / location ---
TZ_NAME = os.getenv("TZ", "Europe/Istanbul").strip()
TZ = ZoneInfo(TZ_NAME)
PRAYER_CITY = os.getenv("PRAYER_CITY", "Istanbul").strip()
PRAYER_COUNTRY = os.getenv("PRAYER_COUNTRY", "Turkey").strip()
PRAYER_METHOD = int(os.getenv("PRAYER_METHOD", "13"))  # 13 = Diyanet (Турция)
MORNING_TIME = os.getenv("MORNING_TIME", "07:30").strip()
SUMMARY_TIME = os.getenv("SUMMARY_TIME", "21:30").strip()
INCOME_TIME = os.getenv("INCOME_TIME", "18:00").strip()

# --- Paths ---
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
EXPORT_DIR = DATA_DIR / "exports"
EXPORT_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "hayot.db"
PLUGINS_DIR = BASE_DIR / "plugins"
PLUGINS_DIR.mkdir(exist_ok=True)

_vault = os.getenv("OBSIDIAN_VAULT_PATH", "./vault").strip()
VAULT_PATH = (BASE_DIR / _vault).resolve() if not os.path.isabs(_vault) else Path(_vault)

# --- Названия намазов (русский) ---
PRAYERS = ["Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"]
PRAYER_TJ = {
    "Fajr": "Фаджр 🌅",
    "Dhuhr": "Зухр ☀️",
    "Asr": "Аср 🌇",
    "Maghrib": "Магриб 🌆",
    "Isha": "Иша 🌙",
}

# Привычки по умолчанию в ежедневном трекере (можно добавлять/удалять свои)
HABITS = {
    "water": "💧 Вода 2 литра",
    "sport": "💪 Спорт / зарядка",
    "sleep": "😴 Сон 8 часов",
    "skincare": "🧴 Уход за собой",
    "read": "📚 Чтение 30 мин",
    "walk": "🚶‍♀️ Прогулка на воздухе",
    "study": "🧠 Учёба / развитие 1 час",
}

CURRENCY_DEFAULT = "TRY"


def now():
    """Текущее время в часовом поясе бота (Стамбул)."""
    return _dt.datetime.now(TZ)


def today():
    """Текущая дата в часовом поясе бота — используйте везде вместо date.today()."""
    return now().date()


def today_iso():
    return today().isoformat()


def missing_secrets():
    miss = []
    if not BOT_TOKEN:
        miss.append("BOT_TOKEN")
    if not AI_API_KEY:
        miss.append("AI_API_KEY")
    return miss
