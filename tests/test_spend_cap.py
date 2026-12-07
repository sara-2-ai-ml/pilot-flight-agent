"""Daily Claude budget: once today's spend reaches the cap, the built-in rules answer."""

from datetime import timedelta

import anthropic
from fastapi.testclient import TestClient

from app.config import Settings
from app.core import clock
from app.core.spend import SpendLedger, budget_reached, record_spend
from app.main import create_app
from tests.test_streaming_and_cost import _ScriptedClient


def _outbound() -> str:
    return (clock.today() + timedelta(days=21)).isoformat()


def _claude_client(**overrides) -> TestClient:
    values = {
        "flight_api_use_mock": True,
        "nlu_use_mock": False,
        "planner_use_mock": False,
        "anthropic_api_key": "test-key",
        "anthropic_model": "claude-sonnet-5-5",
        "anthropic_fast_model": "claude-haiku-5-5",
    }
    values.update(overrides)
    return TestClient(create_app(Settings(**values)))


def test_no_cap_means_claude_is_always_available() -> None:
    settings = Settings(daily_llm_budget_usd=0)
    record_spend(settings, 50.0)  # not even recorded without a cap
    assert budget_reached(settings) is False
    assert SpendLedger(settings.database).spent() == 0.0


def test_spend_adds_up_per_day() -> None:
    settings = Settings(daily_llm_budget_usd=1.0)
    record_spend(settings, 0.4)
    record_spend(settings, 0.4)
    assert round(SpendLedger(settings.database).spent(), 6) == 0.8
    assert budget_reached(settings) is False
    record_spend(settings, 0.3)
    assert budget_reached(settings) is True
    # A new UTC day starts from zero.
    assert SpendLedger(settings.database).spent(day="2000-01-01") == 0.0


def test_calls_are_counted_against_the_cap(monkeypatch) -> None:
    monkeypatch.setattr(anthropic, "Anthropic", _ScriptedClient)
    client = _claude_client(daily_llm_budget_usd=5.0)

    body = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()}"}).json()

    assert body["thinking"]["mode"] == "claude"
    spent = SpendLedger(Settings().database).spent()
    assert round(spent, 6) == round(body["thinking"]["cost_usd"], 6) > 0


def test_reached_cap_switches_to_built_in_rules_and_says_why(monkeypatch) -> None:
    calls: list[dict] = []

    class _CountingClient(_ScriptedClient):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            original = self.messages.create

            def create(**call_kwargs):
                calls.append(call_kwargs)
                return original(**call_kwargs)

            self.messages.create = create

    monkeypatch.setattr(anthropic, "Anthropic", _CountingClient)
    record_spend(Settings(daily_llm_budget_usd=0.01), 0.02)  # today's budget is already used
    client = _claude_client(daily_llm_budget_usd=0.01)

    body = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()}"}).json()

    assert calls == []  # Claude was never called
    assert body["thinking"]["mode"] == "limited"
    assert body["thinking"]["limited_reason"] == "daily_budget"
    assert body["flight_options"]["outbound"]  # search still works
