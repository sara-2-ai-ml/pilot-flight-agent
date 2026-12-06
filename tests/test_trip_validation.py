"""Trip validation — impossible routes and return dates are rejected before search."""

from datetime import timedelta

from app.agent.nlu import enrich_travel_slots
from app.agent.state import AgentState
from app.core import clock
from app.models.agent import Language
from app.models.nlu import TravelSlots


def _state(message: str, *, language: Language = Language.EN) -> AgentState:
    state = AgentState.new(conversation_id="conv-validation", trace_id="trace-validation")
    state.user_message = message
    state.language = language
    return state


def _future(days: int) -> str:
    return (clock.today() + timedelta(days=days)).isoformat()


def test_same_origin_and_destination_asks_for_new_destination() -> None:
    outbound = _future(30)
    state = _state(f"Find flights from CDG to CDG on {outbound}")
    slots = TravelSlots(intent="search_flights", origin="CDG", destination="CDG", travel_date=outbound)

    enriched = enrich_travel_slots(state, slots)

    assert enriched.needs_clarification is True
    assert enriched.destination is None
    assert "same airport" in (enriched.clarification_message or "")


def test_same_route_clarification_is_in_albanian_for_albanian_users() -> None:
    outbound = _future(30)
    state = _state(f"Fluturime nga TIA ne TIA me {outbound}", language=Language.SQ)
    slots = TravelSlots(intent="search_flights", origin="TIA", destination="tia", travel_date=outbound)

    enriched = enrich_travel_slots(state, slots)

    assert enriched.needs_clarification is True
    assert "i njëjti aeroport" in (enriched.clarification_message or "")


def test_return_before_departure_is_rejected() -> None:
    outbound, inbound = _future(40), _future(20)
    state = _state(f"Find flights from TIA to FRA on {outbound}. Return on {inbound}.")
    slots = TravelSlots(
        intent="search_flights",
        origin="TIA",
        destination="FRA",
        travel_date=outbound,
        trip_type="round_trip",
        return_date=inbound,
    )

    enriched = enrich_travel_slots(state, slots)

    assert enriched.needs_clarification is True
    assert enriched.return_date is None
    assert state.flight_search.return_date is None
    assert "before your departure" in (enriched.clarification_message or "")


def test_valid_round_trip_passes_validation() -> None:
    outbound, inbound = _future(20), _future(27)
    state = _state(f"Find flights from TIA to FRA on {outbound}. Return on {inbound}.")
    slots = TravelSlots(
        intent="search_flights",
        origin="TIA",
        destination="FRA",
        travel_date=outbound,
        trip_type="round_trip",
        return_date=inbound,
    )

    enriched = enrich_travel_slots(state, slots)

    assert enriched.origin == "TIA"
    assert enriched.destination == "FRA"
    assert enriched.return_date == inbound
    assert "same airport" not in (enriched.clarification_message or "")
    assert "before your departure" not in (enriched.clarification_message or "")


def test_route_without_date_asks_for_date_instead_of_searching_today() -> None:
    from app.agent.loop import run_chat
    from app.agent.state import InMemoryStateStore
    from app.config import Settings

    store = InMemoryStateStore()
    settings = Settings(nlu_use_mock=True, planner_use_mock=True)
    outbound, inbound = _future(20), _future(21)

    run_chat(
        user_message=f"Find flights from BRU to FCO on {outbound} round-trip returning {inbound}.",
        trace_id="t1",
        conversation_id="conv-ask-date",
        settings=settings,
        store=store,
    )
    state, message = run_chat(
        user_message="actually brussels to tirana",
        trace_id="t2",
        conversation_id="conv-ask-date",
        settings=settings,
        store=store,
    )

    assert "when" in message.lower()
    assert state.flight_search.origin == "BRU" and state.flight_search.destination == "TIA"
    assert state.flight_search.date is None
    assert not state.flight_search.results


def test_change_of_mind_never_auto_selects_a_flight() -> None:
    from app.agent.loop import run_chat
    from app.agent.state import InMemoryStateStore
    from app.config import Settings

    store = InMemoryStateStore()
    settings = Settings(nlu_use_mock=True, planner_use_mock=True)
    conv = "conv-change-of-mind"
    outbound, inbound = _future(20), _future(26)

    def say(text: str):
        return run_chat(user_message=text, trace_id="t", conversation_id=conv, settings=settings, store=store)

    say(f"Find flights from FCO to CDG on {outbound} round-trip returning {inbound}.")
    state, message = say("i changed mind i want to book another flight")
    assert state.pending_approval is None
    assert "nothing has been booked" in message.lower()
    assert state.flight_search.results  # results stay on screen

    state, message = say("Book LH002")
    # Round trip: Pilot asks for the way back instead of picking one itself.
    assert state.pending_approval is None
    assert "way back" in message
    state, _ = say("the first return")
    assert state.pending_approval is not None

    state, message = say("i changed my mind, another flight")
    assert state.pending_approval is None
    assert "nothing has been booked" in message.lower()

    state, _ = say("Book LH003")
    state, _ = say("Book LH011")
    assert state.pending_approval is not None
    assert state.pending_approval["flight"]["id"] == "LH003"
    assert state.pending_approval["return_flight"]["id"] == "LH011"
