import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DB_PORT", "not-a-port"),
        ("DB_PORT", "65536"),
        ("PROVIDER_RETRY_ATTEMPTS", "0"),
        ("PROVIDER_RETRY_ATTEMPTS", "six"),
        ("PROVIDER_RETRY_BASE_DELAY", "nan"),
        ("PROVIDER_RETRY_BASE_DELAY", "10.1"),
        ("DATA_MAX_AGE_DAYS", "31"),
        ("TRAIN_SEED", "invalid"),
        ("LOG_LEVEL", "VERBOSE"),
    ],
)
def test_invalid_configuration_fails_fast(name, value):
    env = os.environ.copy()
    for key in (
        "DB_PORT",
        "PROVIDER_RETRY_ATTEMPTS",
        "PROVIDER_RETRY_BASE_DELAY",
        "DATA_MAX_AGE_DAYS",
        "TRAIN_SEED",
        "LOG_LEVEL",
    ):
        env.pop(key, None)
    env[name] = value

    result = subprocess.run(
        [sys.executable, "-c", "import agent.config"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert name in result.stderr


def test_default_configuration_loads():
    env = os.environ.copy()
    for key in (
        "DB_PORT",
        "PROVIDER_RETRY_ATTEMPTS",
        "PROVIDER_RETRY_BASE_DELAY",
        "DATA_MAX_AGE_DAYS",
        "TRAIN_SEED",
        "LOG_LEVEL",
    ):
        env.pop(key, None)

    result = subprocess.run(
        [sys.executable, "-c", "import agent.config"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
