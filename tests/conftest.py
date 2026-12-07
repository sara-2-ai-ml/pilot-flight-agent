"""Shared pytest fixtures."""

import os
from datetime import date

# Most API tests exercise the agent, not login: they run with login off.
# tests/test_auth.py and tests/test_history.py build apps with login on.
os.environ["AUTH_ENABLED"] = "false"

# The suite runs against PostgreSQL. It uses TEST_DATABASE_URL — never DATABASE_URL —
# and empties every table before each test, so it refuses any database whose name
# does not contain "test" (a typo must never wipe the live demo).
import re as _re

def _test_database_url() -> str:
    """TEST_DATABASE_URL from the environment, or else from the project's .env file."""
    value = os.environ.get("TEST_DATABASE_URL", "").strip()
    if value:
        return value
    from pathlib import Path

    from dotenv import dotenv_values

    env_file = Path(__file__).resolve().parents[1] / ".env"
    if env_file.is_file():
        return (dotenv_values(env_file).get("TEST_DATABASE_URL") or "").strip()
    return ""


TEST_DATABASE_URL = _test_database_url()
if not TEST_DATABASE_URL:
    raise SystemExit(
        "Set TEST_DATABASE_URL to an empty PostgreSQL database for tests, e.g.\n"
        "  TEST_DATABASE_URL=postgresql://postgres@localhost:5432/pilot_test\n"
        "(a Neon branch called pilot_test works too).",
    )
_database_name = _re.sub(r"[?#].*$", "", TEST_DATABASE_URL).rsplit("/", 1)[-1]
if "test" not in _database_name.lower():
    raise SystemExit(
        f"Refusing to run tests on database '{_database_name}': every table is emptied before "
        "each test. Use a database whose name contains 'test'.",
    )
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import pytest

from app.agent.state import configure_state_store
from app.agent.workers import reset_worker_registry
from app.config import get_settings
from app.core import clock

# Tests are written against a fixed calendar so they never start failing as real
# dates pass. Individual tests can re-pin with ``clock.freeze_today(...)``.
TEST_TODAY = date(2026, 9, 1)
from app.tools.adapters import clear_tool_adapter_cache


@pytest.fixture(autouse=True)
def force_mock_llm_for_tests(monkeypatch) -> None:
    monkeypatch.setenv("NLU_USE_MOCK", "true")
    monkeypatch.setenv("PLANNER_USE_MOCK", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    from app.guardrails.rate_limit import reset_rate_limiter

    reset_rate_limiter()
    yield
    reset_rate_limiter()


@pytest.fixture(autouse=True)
def reset_circuit_breakers() -> None:
    from app.core.circuit_breaker import reset_circuit_breaker

    reset_circuit_breaker()
    yield
    reset_circuit_breaker()


@pytest.fixture(autouse=True)
def clean_database() -> None:
    """Every test starts from empty tables."""
    from sqlalchemy import text

    from app.db import get_engine

    get_settings.cache_clear()
    database = get_settings().database
    configure_state_store(database)
    with get_engine(database).begin() as connection:
        connection.execute(text("TRUNCATE conversation_states, users, auth_sessions, bookings, booking_audit, user_preferences, llm_daily_spend"))
    yield


@pytest.fixture(autouse=True)
def fresh_tool_wiring() -> None:
    get_settings.cache_clear()
    clear_tool_adapter_cache()
    reset_worker_registry()
    yield
    get_settings.cache_clear()
    clear_tool_adapter_cache()
    reset_worker_registry()


@pytest.fixture(autouse=True)
def pinned_today():
    clock.freeze_today(TEST_TODAY)
    yield TEST_TODAY
    clock.freeze_today(None)
