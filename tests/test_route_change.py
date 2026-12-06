"""Route change and destination clarification tests."""

from datetime import date

from app.agent.loop import run_chat
from app.agent.state import InMemoryStateStore
from app.config import Settings
from app.core import clock


def test_destination_change_after_search_does_not_idle() -> None:
    store = InMemoryStateStore()

    first_state, _ = run_chat(
        user_message="Find flights TIA to FRA on 2027-09-15",
        trace_id="trace1",
        conversation_id="conv-route-change",
        store=store,
    )
    assert first_state.flight_search.destination == "FRA"

    second_state, second_message = run_chat(
        user_message="i want to go to belgium",
        trace_id="trace2",
        conversation_id="conv-route-change",
        store=store,
    )

    assert "Where would you like to fly from" in second_message or "flying from" in second_message.lower()
    assert second_state.flight_search.destination == "BRU"
    assert second_state.flight_search.origin is None
    assert second_state.flight_search.results == []


def test_find_tickets_after_destination_change_does_not_reuse_old_route() -> None:
    store = InMemoryStateStore()
    conversation_id = "conv-find-tickets"

    run_chat(
        user_message="Find flights TIA to FRA on 2027-09-15",
        trace_id="trace1",
        conversation_id=conversation_id,
        store=store,
    )
    run_chat(
        user_message="i want to go to belgium",
        trace_id="trace2",
        conversation_id=conversation_id,
        store=store,
    )
    third_state, third_message = run_chat(
        user_message="find me tickets",
        trace_id="trace3",
        conversation_id=conversation_id,
        store=store,
    )

    assert "FRA" not in third_message or "e.g." in third_message
    assert (
        "Where would you like to fly from" in third_message
        or "flying from" in third_message.lower()
        or "Where would you like to go" in third_message
    )
    assert third_state.flight_search.destination == "BRU"
    assert third_state.flight_search.origin is None


def test_complaint_resets_stale_results() -> None:
    store = InMemoryStateStore()
    conversation_id = "conv-complaint"

    run_chat(
        user_message="Find flights TIA to FRA on 2027-09-15",
        trace_id="trace1",
        conversation_id=conversation_id,
        store=store,
    )
    state, message = run_chat(
        user_message="no these are wrong",
        trace_id="trace2",
        conversation_id=conversation_id,
        store=store,
    )

    assert "Sorry about the confusion" in message or "confusion" in message.lower()
    assert state.flight_search.results == []
    assert state.flight_search.origin is None
    assert state.flight_search.destination is None


def test_tirane_belgium_this_month_asks_for_day_before_search() -> None:
    store = InMemoryStateStore()

    state, message = run_chat(
        user_message="so tirane to belgium this month , find cheapest price",
        trace_id="trace1",
        store=store,
    )

    assert "day" in message.lower() and "month" in message.lower()
    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "BRU"
    assert state.flight_search.results == []


def test_durres_then_country_destination_change_preserves_valid_context() -> None:
    # "15 September" must already be in the past for this scenario.
    clock.freeze_today(date(2026, 9, 17))
    store = InMemoryStateStore()
    conversation_id = "conv-durres-country-change"
    settings = Settings(nlu_use_mock=True, planner_use_mock=True, max_llm_calls=0)

    run_chat(
        user_message="Help me find a weekend flight from Tirana to somewhere in Europe",
        trace_id="trace1",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )
    durres_state, durres_message = run_chat(
        user_message="dua te shkoj ne durres",
        trace_id="trace2",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )
    dated_state, dated_message = run_chat(
        user_message="ne 15 spetember",
        trace_id="trace3",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )
    final_state, final_message = run_chat(
        user_message="to greece",
        trace_id="trace4",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )

    # Durrës is served by Tirana airport (TIA) — the same airport as the origin,
    # so the agent must ask for a different destination instead of searching TIA → TIA.
    assert durres_state.flight_search.destination is None
    assert "same airport" in durres_message or "njëjti aeroport" in durres_message
    assert "Dresden" not in durres_message
    assert dated_state.flight_search.date is None
    assert "passed" in dated_message.lower() or "kaluar" in dated_message.lower()
    assert "Dresden" not in dated_message
    assert "budget exceeded" not in final_message.lower()
    assert "Greece" in final_message
    assert final_state.flight_search.origin == "TIA"
    assert final_state.flight_search.destination is None
    assert final_state.flight_search.date is None
    assert final_state.user_context["destination_region"] == "Greece"
    assert final_state.language == dated_state.language


def test_country_change_replaces_only_stale_destination() -> None:
    store = InMemoryStateStore()
    conversation_id = "conv-country-replace"
    settings = Settings(nlu_use_mock=True, planner_use_mock=True)

    run_chat(
        user_message="Find flights from Tirana to Berlin on 2026-09-20",
        trace_id="trace1",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )
    state, message = run_chat(
        user_message="actually, to Spain",
        trace_id="trace2",
        conversation_id=conversation_id,
        settings=settings,
        store=store,
    )

    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination is None
    assert state.flight_search.date == "2026-09-20"
    assert state.user_context["destination_region"] == "Spain"
    assert "city" in message.lower() and "Spain" in message
