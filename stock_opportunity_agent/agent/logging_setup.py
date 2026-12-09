"""Rotating file logging shared by the app, the setup tools and the tests."""
import logging
import sys
from logging.handlers import RotatingFileHandler

_CONFIGURED = False


def setup_logging(log_dir, level="INFO"):
    """Configure the root logger once per process (Streamlit re-runs scripts)."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        handler = RotatingFileHandler(log_dir / "app.log", maxBytes=1_000_000,
                                      backupCount=5, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(formatter)
    root.addHandler(handler)
    _CONFIGURED = True
