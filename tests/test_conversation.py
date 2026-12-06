"""Conversation handler tests."""

from app.agent.conversation import (
    handle_turn_during_pending_approval,
    is_date_change_intent,
    should_ask_for_travel_date,
)
from app.agent.loop import run_chat
from app.agent.state import AgentState, InMemoryStateStore
from app.guardrails.approval import queue_step_for_approval
from app.models.nlu import TravelSlots
from app.models.planning import PlanStep, Worker


def _state(message: str) -> AgentState:
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    state.user_message = message
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "CDG"
    state.flight_search.date = "2026-09-04"
    state.flight_search.selected_option_id = "LH001"
    return state


def _queue_approval(state: AgentState) -> None:
    step = PlanStep(id="booking", worker=Worker.BOOKING, action="create_booking")
    queue_step_for_approval(state, step)


def test_confirm_intent_does_not_match_substrings() -> None:
    from app.agent.conversation import is_confirm_intent

    assert is_confirm_intent("Any updates?") is False
    assert is_confirm_intent("ok book it") is True


def test_should_ask_for_travel_date_on_book_without_date() -> None:
    slots = TravelSlots(
        intent="book_flight",
        origin="TIA",
        destination="CDG",
        travel_date=None,
    )

    assert should_ask_for_travel_date(slots, "book my flight tirana to france") is True


def test_date_change_intent_detected() -> None:
    assert is_date_change_intent("i have to choose date") is True


def test_pending_approval_date_change_resets_hold() -> None:
    state = _state("i have to choose date")
    _queue_approval(state)

    reply = handle_turn_during_pending_approval(
        state,
        TravelSlots(intent="other"),
    )

    assert state.pending_approval is None
    assert reply is not None
    assert "travel" in reply.lower()


def test_pending_approval_confirm_guidance() -> None:
    state = _state("yes confirm")
    _queue_approval(state)

    reply = handle_turn_during_pending_approval(
        state,
        TravelSlots(intent="other"),
    )

    assert state.pending_approval is not None
    assert "Pay & book" in (reply or "")


def test_pending_approval_complaint_resets() -> None:
    state = _state("you made things wrong")
    _queue_approval(state)

    reply = handle_turn_during_pending_approval(
        state,
        TravelSlots(intent="other"),
    )

    assert state.pending_approval is None
    assert "sorry" in (reply or "").lower()


def test_run_chat_asks_for_date_before_booking() -> None:
    store = InMemoryStateStore()

    _state, message = run_chat(
        user_message="book my flight from tirana to france",
        trace_id="trace1",
        store=store,
    )

    assert "travel" in message.lower()
    assert "TIA" in message or "tirana" in message.lower()
    assert _state.pending_approval is None


def test_albanian_date_follow_up_preserves_route_and_asks_only_date_ambiguity() -> None:
    store = InMemoryStateStore()
    conversation_id = "conv-albanian-date-follow-up"

    first_state, first_message = run_chat(
        user_message="dua një fluturim nga Tirana në Romë",
        trace_id="trace1",
        conversation_id=conversation_id,
        store=store,
    )

    assert first_state.flight_search.origin == "TIA"
    assert first_state.flight_search.destination == "FCO"
    assert "dat" in first_message.lower() or "when" in first_message.lower()

    second_state, second_message = run_chat(
        user_message="muaji tetor data 15 17",
        trace_id="trace2",
        conversation_id=conversation_id,
        store=store,
    )

    assert second_state.flight_search.origin == "TIA"
    assert second_state.flight_search.destination == "FCO"
    assert second_state.flight_search.date is not None
    assert second_state.flight_search.date.endswith("-10-15")
    assert second_state.flight_search.return_date is not None
    assert second_state.flight_search.return_date.endswith("-10-17")
    assert "nisje" in second_message.lower()
    assert "kthim" in second_message.lower()
    assert "nga po nisni" not in second_message.lower()
    assert "fly from and to" not in second_message.lower()


def test_iso_date_only_follow_up_preserves_existing_route() -> None:
    store = InMemoryStateStore()
    conversation_id = "conv-date-only-follow-up"

    run_chat(
        user_message="book my flight from Tirana to Rome",
        trace_id="trace1",
        conversation_id=conversation_id,
        store=store,
    )
    state, message = run_chat(
        user_message="2026-10-15",
        trace_id="trace2",
        conversation_id=conversation_id,
        store=store,
    )

    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "FCO"
    assert state.flight_search.date == "2026-10-15"
    assert "fly from and to" not in message.lower()
    assert "where would you like to go" not in message.lower()


def test_full_albanian_partial_slot_conversation_preserves_route_and_language() -> None:
    from app.config import Settings

    store = InMemoryStateStore()
    conversation_id = "conv-full-albanian-partial-slots"
    settings = Settings(nlu_use_mock=True, max_iterations=50)
    messages = [
        "dua nje fluturim",
        "une jam ne tirane dhe dua te vete germany",
        "berlin",
        "im am in trana and want to go to berlin",
        "17 october",
    ]
    replies: list[str] = []

    for index, message in enumerate(messages, start=1):
        state, reply = run_chat(
            user_message=message,
            trace_id=f"trace{index}",
            conversation_id=conversation_id,
            store=store,
            settings=settings,
        )
        replies.append(reply)
        assert state.language.value == "sq"

    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "BER"
    # Named-month dates are normalised to ISO (year taken from the pinned test calendar).
    assert state.flight_search.date == "2026-10-17"
    assert "gjermani" in replies[1].lower()
    assert "qytet" in replies[1].lower()
    assert "where would" not in " ".join(replies).lower()
    assert "which city" not in " ".join(replies).lower()
    assert "fly from and to" not in replies[-1].lower()


def test_explicit_language_and_country_context_conversation_does_not_exhaust_budget() -> None:
    from app.config import Settings

    store = InMemoryStateStore()
    settings = Settings(nlu_use_mock=True, planner_use_mock=True, max_iterations=1)
    conversation_id = "conv-country-language-regression"
    messages = [
        "hi",
        "une dua te duhetoj ne spanje",
        "fol shqip",
        "bercelona",
        "i will depature from greece",
    ]
    replies: list[str] = []

    for index, message in enumerate(messages, start=1):
        state, reply = run_chat(
            user_message=message,
            trace_id=f"trace{index}",
            conversation_id=conversation_id,
            store=store,
            settings=settings,
        )
        replies.append(reply)

    assert state.language.value == "sq"
    assert state.user_context["explicit_language"] == "sq"
    assert state.user_context["origin_region"] == "Greece"
    assert state.flight_search.origin is None
    assert state.flight_search.destination == "BCN"
    assert state.iteration_count == 5
    assert state.llm_call_count == 0
    assert state.tool_history == []
    assert state.replan_count == 0
    assert state.step_retry_counts == {}
    assert "budget exceeded" not in " ".join(replies).lower()
    assert "greqi" in replies[-1].lower()
    assert "qytet" in replies[-1].lower()
    assert all("where" not in reply.lower() and "which" not in reply.lower() for reply in replies[2:])


def test_run_chat_during_pending_approval_keeps_context() -> None:
    store = InMemoryStateStore()

    first_state, _ = run_chat(
        user_message="Book flights TIA to FRA on 2027-09-15",
        trace_id="trace1",
        store=store,
    )
    assert first_state.pending_approval is not None

    second_state, message = run_chat(
        user_message="i have to choose date",
        trace_id="trace2",
        conversation_id=first_state.conversation_id,
        store=store,
    )

    assert "travel" in message.lower()
    assert second_state.pending_approval is None
    assert "I'm ready to help" not in message
