"""Small, explicit reliability helpers for external data providers."""
import logging
import random
import time

import requests

log = logging.getLogger(__name__)


def is_retryable_provider_error(exc, additional_exceptions=()):
    """Return true only for transient transport/rate-limit failures or explicit provider errors."""
    if isinstance(exc, requests.RequestException):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return status is None or status == 429 or status >= 500
    return isinstance(exc, tuple(additional_exceptions))


def retry_call(operation, *, attempts=3, base_delay=0.5, should_retry=None, sleep=time.sleep):
    """Retry transient provider operations with bounded exponential backoff."""
    attempts = max(1, int(attempts))
    if should_retry is None:
        should_retry = is_retryable_provider_error

    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:
            if attempt >= attempts or not should_retry(exc):
                raise
            delay = max(0.0, float(base_delay)) * (2 ** (attempt - 1))
            delay += random.uniform(0, min(0.25, delay * 0.2))
            log.warning(
                "Provider request failed (attempt %s/%s); retrying in %.2fs: %s",
                attempt, attempts, delay, exc,
            )
            sleep(delay)
    raise RuntimeError("Retry loop ended unexpectedly")
