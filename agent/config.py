import math
import os
from pathlib import Path
from dotenv import load_dotenv
from .logging_setup import setup_logging

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
MODEL_DIR = DATA_DIR / "models"
LOG_DIR = ROOT / "logs"
BACKUP_DIR = ROOT / "backups"
MIGRATIONS_DIR = ROOT / "migrations"
for _folder in (DATA_DIR, MODEL_DIR, LOG_DIR):
    _folder.mkdir(parents=True, exist_ok=True)


def _int_env(name, default):
    value = os.getenv(name, str(default)).strip()
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a whole number; received an invalid value.") from exc


def _float_env(name, default):
    value = os.getenv(name, str(default)).strip()
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number; received an invalid value.") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number.")
    return result


# --- MySQL (local). Credentials come from .env only and never reach the browser. ---
DB_HOST = os.getenv("DB_HOST", "127.0.0.1").strip() or "127.0.0.1"
DB_PORT = _int_env("DB_PORT", 3306)
if not 1 <= DB_PORT <= 65535:
    raise ValueError("DB_PORT must be between 1 and 65535.")
DB_NAME = os.getenv("DB_NAME", "stock_agent").strip() or "stock_agent"
DB_USER = os.getenv("DB_USER", "stock_agent").strip() or "stock_agent"
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# --- Research settings ---
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "").strip()
MASSIVE_API_KEY = os.getenv("MASSIVE_API_KEY", "").strip()
_retry_attempts = _int_env("PROVIDER_RETRY_ATTEMPTS", 3)
if not 1 <= _retry_attempts <= 5:
    raise ValueError("PROVIDER_RETRY_ATTEMPTS must be between 1 and 5.")
PROVIDER_RETRY_ATTEMPTS = _retry_attempts
_retry_delay = _float_env("PROVIDER_RETRY_BASE_DELAY", 0.5)
if not 0 <= _retry_delay <= 10:
    raise ValueError("PROVIDER_RETRY_BASE_DELAY must be between 0 and 10 seconds.")
PROVIDER_RETRY_BASE_DELAY = _retry_delay
_max_age = _int_env("DATA_MAX_AGE_DAYS", 7)
if not 1 <= _max_age <= 30:
    raise ValueError("DATA_MAX_AGE_DAYS must be between 1 and 30.")
DATA_MAX_AGE_DAYS = _max_age
NEWS_QUERY = os.getenv("NEWS_QUERY", "US stock market earnings guidance").strip() or "US stock market earnings guidance"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
if LOG_LEVEL not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
    raise ValueError("LOG_LEVEL must be one of CRITICAL, ERROR, WARNING, INFO, DEBUG.")
TRAIN_SEED = _int_env("TRAIN_SEED", 42)
HORIZON_DAYS = 5
ROUND_TRIP_COST = 0.002
MIN_TRAIN_ROWS = 300
MIN_CALIBRATION_ROWS = 100

setup_logging(LOG_DIR, LOG_LEVEL)
