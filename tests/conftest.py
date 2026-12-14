"""Keep pytest diagnostics out of the user's real application log."""
import logging

import pytest


@pytest.fixture(autouse=True)
def isolate_application_file_logging():
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_stock_agent_handler", False):
            root.removeHandler(handler)
            handler.close()
    yield
    for handler in list(root.handlers):
        if getattr(handler, "_stock_agent_handler", False):
            root.removeHandler(handler)
            handler.close()
