"""The "How Pilot thinks" payload on /chat, and the limited-mode signal."""

from datetime import timedelta

import anthropic
import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.core import clock
from app.core.turn_insights import collect_turn_insights, note_fallback, note_plan
from app.main import create_app


class _FailingMessages:
    def create(self, **_kwargs):
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.APIConnectionError(request=request)


class _FailingClient:
    messages = _FailingMessages()


def _client(**overrides) -> TestClient:
    values = {"flight_api_use_mock": True, "planner_use_mock": True, "nlu_use_mock": True}
    values.update(overrides)
    return TestClient(create_app(Settings(**values)))


def _outbound() -> str:
    return (clock.today() + timedelta(days=21)).isoformat()


def test_search_turn_explains_understanding_plan_and_tools() -> None:
    client = _client()
    body = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()} for 2 people"}).json()

    thinking = body["thinking"]
    assert thinking["mode"] == "offline"
    assert thinking["fallbacks"] == []
    assert thinking["understood"]["source"] == "rules"
    slots = thinking["understood"]["slots"]
    assert slots["origin"] == "TIA"
    assert slots["destination"] == "FRA"
    assert slots["travel_date"] == _outbound()
    assert slots["passengers"] == 2

    plan = thinking["plan"]
    assert plan["source"] == "rules"
    assert "search_flights" in [step["action"] for step in plan["steps"]]
    assert all(step["status"] in {"pending", "in_progress", "completed", "failed", "skipped"} for step in plan["steps"])

    actions = [tool["action"] for tool in thinking["tools"]]
    assert "search_flights" in actions
    assert all(tool["status"] for tool in thinking["tools"])

    assert thinking["safety"] == {"input_checked": True, "awaiting_approval": False, "reply_redacted": False}
    assert isinstance(thinking["latency_ms"], int)


def test_tools_list_only_this_turn() -> None:
    client = _client()
    first = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()}"}).json()
    second = client.post(
        "/chat",
        json={"message": "Thanks", "conversation_id": first["conversation_id"]},
    ).json()

    assert "search_flights" in [tool["action"] for tool in first["thinking"]["tools"]]
    assert "search_flights" not in [tool["action"] for tool in second["thinking"]["tools"]]


def test_booking_turn_reports_approval_gate_without_names() -> None:
    client = _client()
    first = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()}"}).json()
    body = client.post(
        "/chat",
        json={"message": "Book the first one for Ana Krasniqi", "conversation_id": first["conversation_id"]},
    ).json()

    thinking = body["thinking"]
    assert body.get("pending_approval") is not None
    assert thinking["safety"]["awaiting_approval"] is True
    assert "Krasniqi" not in str(thinking)


def test_claude_outage_switches_to_limited_mode(monkeypatch) -> None:
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_kwargs: _FailingClient())
    client = _client(nlu_use_mock=False, planner_use_mock=False, anthropic_api_key="test-key")

    body = client.post("/chat", json={"message": f"Find flights from TIA to FRA on {_outbound()}"}).json()

    thinking = body["thinking"]
    assert thinking["mode"] == "limited"
    assert "understanding" in thinking["fallbacks"]
    assert thinking["understood"]["source"] == "rules"
    assert "Found" in body["message"]


def test_notes_are_ignored_outside_a_request() -> None:
    note_fallback("planning")
    note_plan(source="claude")

    with collect_turn_insights() as insights:
        note_fallback("planning")
        note_fallback("planning")
    assert insights.fallbacks == ["planning"]
