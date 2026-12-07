"""When the LLM is unreachable (bad key, no credits, outage), the agent degrades gracefully."""

from datetime import timedelta

import anthropic
import httpx

from app.agent.loop import run_chat
from app.agent.nlu import LlmNluExtractor, NluUnavailableError
from app.agent.planning import LlmPlanner, PlannerUnavailableError
from app.agent.state import AgentState, InMemoryStateStore
from app.config import Settings
from app.core import clock


class _FailingMessages:
    def create(self, **_kwargs):
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        raise anthropic.APIConnectionError(request=request)


class _FailingClient:
    messages = _FailingMessages()


def _llm_settings() -> Settings:
    return Settings(
        nlu_use_mock=False,
        planner_use_mock=False,
        anthropic_api_key="test-key",
    )


def test_llm_nlu_wraps_api_errors() -> None:
    state = AgentState.new(conversation_id="c1", trace_id="t1")
    state.user_message = "Find flights from TIA to FRA"
    extractor = LlmNluExtractor(_llm_settings(), client=_FailingClient())

    try:
        extractor.extract(state)
    except NluUnavailableError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected NluUnavailableError")


def test_llm_planner_wraps_api_errors() -> None:
    state = AgentState.new(conversation_id="c2", trace_id="t2")
    state.user_message = "Find flights from TIA to FRA"
    planner = LlmPlanner(_llm_settings(), client=_FailingClient())

    try:
        planner.create_plan(state)
    except PlannerUnavailableError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected PlannerUnavailableError")


def test_chat_falls_back_to_heuristics_when_llm_is_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_kwargs: _FailingClient())
    outbound = (clock.today() + timedelta(days=14)).isoformat()

    state, message = run_chat(
        user_message=f"Find flights from TIA to FRA on {outbound} one-way for 1 passenger(s).",
        trace_id="trace-fallback",
        settings=_llm_settings(),
        store=InMemoryStateStore(),
    )

    assert "TIA" in message and "FRA" in message
    assert state.flight_search.results


class _TextBlock:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _Response:
    def __init__(self, text: str) -> None:
        self.content = [_TextBlock(text)]
        self.usage = None


class _ScriptedClient:
    """Returns prose-wrapped JSON for NLU and garbage for the planner, like a chatty LLM."""

    def __init__(self, nlu_text: str, planner_text: str) -> None:
        outer = self

        class _Messages:
            def create(self, **kwargs):
                system = kwargs.get("system", "")
                if isinstance(system, list):  # cached system prompt blocks
                    system = " ".join(block["text"] for block in system)
                is_planner = "plan" in system.lower() and "steps" in system.lower()
                return _Response(outer.planner_text if is_planner else outer.nlu_text)

        self.nlu_text = nlu_text
        self.planner_text = planner_text
        self.messages = _Messages()


def test_prose_wrapped_llm_output_does_not_crash_chat(monkeypatch) -> None:
    outbound = (clock.today() + timedelta(days=14)).isoformat()
    nlu_text = (
        "Sure! Here are the extracted slots:\n```json\n"
        f'{{"intent": "search_flights", "origin": "TIA", "destination": "FRA", '
        f'"travel_date": "{outbound}", "trip_type": "round_trip", "return_date": "{outbound}", '
        '"passengers": 1, "needs_clarification": false}\n```'
    )
    client = _ScriptedClient(nlu_text=nlu_text, planner_text="I think you should search flights first.")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_kwargs: client)

    state, message = run_chat(
        user_message=(
            f"Find flights from TIA to FRA on {outbound} round-trip returning {outbound} "
            "for 1 passenger(s)."
        ),
        trace_id="trace-prose",
        settings=_llm_settings(),
        store=InMemoryStateStore(),
    )

    assert "TIA" in message and "FRA" in message
    assert state.flight_search.return_date == outbound
    assert state.flight_search.results
