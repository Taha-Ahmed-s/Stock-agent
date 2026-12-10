"""Small, explicit reliability helpers for external data providers."""
import logging
import random
import time

import requests

log = logging.getLogger(__name__)


def retry_call(operation, *, attempts=3, base_delay=0.5, should_retry=None, sleep=time.sleep):
    """Retry transient provider operations with bounded exponential backoff.

    Requests errors are retryable by default except most 4xx responses. Callers
    may provide a predicate for provider-specific exception types.
    """
    attempts = max(1, int(attempts))
    if should_retry is None:
        def should_retry(exc):
            if not isinstance(exc, requests.RequestException):
                return False
            status = getattr(getattr(exc, "response", None), "status_code", None)
            return status is None or status == 429 or status >= 500

    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:
            if attempt >= attempts or not should_retry(exc):
                raise
            delay = base_delay * (2 ** (attempt - 1))
            delay += random.uniform(0, min(0.25, delay * 0.2))
            log.warning(
                "Provider request failed (attempt %s/%s); retrying in %.2fs: %s",
                attempt, attempts, delay, exc,
            )
            sleep(delay)
    raise RuntimeError("Retry loop ended unexpectedly")
