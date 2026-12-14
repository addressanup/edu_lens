"""Isolate test collection and execution from server credentials and real student records."""
import os

import pytest


def pytest_configure(config):
    # src.api.main loads dotenv at import time, before any fixtures run.
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    env.setenv("PYTHON_DOTENV_DISABLED", "1")
    for key in ("OPENAI_API_KEY", "EDULENS_RECORD_DB", "EDULENS_RECORD_KEY_HASHES"):
        env.setenv(key, "")
    if os.getenv("EDULENS_REALTIME_MODEL") not in ("gpt-realtime-2.1", "gpt-realtime-2.1-mini"):
        env.delenv("EDULENS_REALTIME_MODEL", raising=False)
