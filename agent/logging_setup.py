"""Rotating file logging shared by the app, setup tools and tests."""
import logging
import sys
from logging.handlers import RotatingFileHandler

_HANDLER_MARKER = "_stock_agent_handler"


def setup_logging(log_dir, level="INFO"):
    """Configure exactly one Stock Agent root handler, including after module reloads."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))

    # A module-level boolean is not sufficient: Streamlit reloads modules and can
    # leave the old root handler attached. Identify handlers on the logger itself.
    existing = [handler for handler in root.handlers
                if getattr(handler, _HANDLER_MARKER, False)]
    if existing:
        keeper = existing[0]
        for duplicate in existing[1:]:
            root.removeHandler(duplicate)
            duplicate.close()
        keeper.setLevel(getattr(logging, str(level).upper(), logging.INFO))
        return

    try:
        handler = RotatingFileHandler(
            log_dir / "app.log", maxBytes=1_000_000,
            backupCount=5, encoding="utf-8",
        )
    except OSError:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))
    setattr(handler, _HANDLER_MARKER, True)
    root.addHandler(handler)
