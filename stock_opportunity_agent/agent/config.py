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
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return int(default)


# --- MySQL (local). Credentials come from .env only and never reach the browser. ---
DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = _int_env("DB_PORT", 3306)
DB_NAME = os.getenv("DB_NAME", "stock_agent")
DB_USER = os.getenv("DB_USER", "stock_agent")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# --- Research settings ---
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "ResearchAgent contact@example.com")
NEWS_QUERY = os.getenv("NEWS_QUERY", "US stock market earnings guidance")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
TRAIN_SEED = _int_env("TRAIN_SEED", 42)
HORIZON_DAYS = 5
ROUND_TRIP_COST = 0.002
MIN_TRAIN_ROWS = 300
MIN_CALIBRATION_ROWS = 100

setup_logging(LOG_DIR, LOG_LEVEL)
