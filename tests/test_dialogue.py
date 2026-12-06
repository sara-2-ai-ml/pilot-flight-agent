"""Dialogue acts — Pilot understands what the user means once flights are on screen.

The same intent is phrased many ways (English and Albanian). Each paraphrase must
resolve to the same act and, for selections, to the same listed flight. Pilot must
never book a flight the user did not single out.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.agent.dialogue import (
    CHOSEN_FLIGHT_KEY,
    detect_dialogue_act,
    parse_date_shift,
    resolve_flight_reference,
)
from app.agent.loop import run_chat
from app.agent.nlu import LlmNluExtractor
from app.agent.state import AgentState, InMemoryStateStore
from app.config import Settings
from app.core import clock
from app.models.flight import FlightOption
from app.models.nlu import FlightReference, TravelSlots


def _date(days: int = 30) -> str:
    return (clock.today() + timedelta(days=days)).isoformat()


def _options(day: str) -> list[FlightOption]:
    # Mirrors the mock provider: 06:30 / 12:15 / 18:00, 2h15 block.
    times = (("LH001", "06:30", "08:45"), ("LH002", "12:15", "14:30"), ("LH003", "18:00", "20:15"))
    return [
        FlightOption(
            id=flight_id,
            origin="TIA",
            destination="FRA",
            departure_time=f"{day}T{dep}",
            arrival_time=f"{day}T{arr}",
        )
        for flight_id, dep, arr in times
    ]


def _state_with_results(message: str) -> AgentState:
    day = _date()
    state = AgentState.new(conversation_id="conv-dialogue", trace_id="trace-dialogue")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "FRA"
    state.flight_search.date = day
    state.flight_search.results = _options(day)
    state.user_message = message
    return state


def _detect(message: str, slots: TravelSlots | None = None) -> TravelSlots:
    state = _state_with_results(message)
    return detect_dialogue_act(state, slots or TravelSlots(needs_clarification=True))


def _resolved_id(message: str) -> str | None:
    state = _state_with_results(message)
    slots = detect_dialogue_act(state, TravelSlots(needs_clarification=True))
    assert slots.dialogue_act == "select_flight", f"{message!r} → {slots.dialogue_act}"
    resolved = resolve_flight_reference(state, slots.flight_ref)
    return resolved.option.id if resolved.option else None


# ---------------------------------------------------------------------------
# Paraphrases: picking a flight
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        # by time of day
        ("I'll take the evening one", "LH003"),
        ("the evening flight please", "LH003"),
        ("book the morning one", "LH001"),
        ("Let's go with the afternoon flight", "LH002"),
        ("e dua atë të mbrëmjes", "LH003"),
        ("rezervo fluturimin e mengjesit", "LH001"),
        ("atë të pasdites", "LH002"),
        # by position
        ("the first one", "LH001"),
        ("Second", "LH002"),
        ("the last one", "LH003"),
        ("option 2", "LH002"),
        ("I want the third flight", "LH003"),
        ("e dyta", "LH002"),
        ("të fundit", "LH003"),
        # by clock time
        ("the 18:00 one", "LH003"),
        ("book the 12:15 flight", "LH002"),
        ("the 6:30am flight", "LH001"),
        ("I'll take the one at 6pm", "LH003"),
        # by id
        ("LH002 please", "LH002"),
        ("Book LH003", "LH003"),
        ("book lh 001", "LH001"),
        # superlatives
        ("the earliest one", "LH001"),
        ("give me the latest flight", "LH003"),
        # polite requests are requests, not questions
        ("Can I take the evening one?", "LH003"),
        ("could you book the morning flight?", "LH001"),
        # "changed my mind" followed by a new pick is a pick
        ("I changed my mind, the evening one", "LH003"),
        ("actually the morning one", "LH001"),
    ],
)
def test_selection_paraphrases_resolve_to_the_same_flight(message: str, expected: str) -> None:
    assert _resolved_id(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        "Thanks",
        "just a second",
        "wait a second please",
        "ok",
        "show me evening flights",
        "can you find morning flights instead?",
    ],
)
def test_messages_that_do_not_pick_a_flight(message: str) -> None:
    assert _detect(message).dialogue_act != "select_flight"


def test_new_route_or_date_is_a_new_search_not_a_selection() -> None:
    day = _date(40)
    slots = TravelSlots(origin="TIA", destination="MUC", travel_date=day)
    detected = _detect(f"the evening flight from Tirana to Munich on {day}", slots)
    assert detected.dialogue_act is None


def test_selection_without_results_is_not_a_selection() -> None:
    state = AgentState.new(conversation_id="c", trace_id="t")
    state.user_message = "the evening one"
    detected = detect_dialogue_act(state, TravelSlots(needs_clarification=True))
    assert detected.dialogue_act is None


def test_time_of_day_used_for_picking_is_not_kept_as_a_search_filter() -> None:
    detected = _detect("the evening one", TravelSlots(time_of_day="evening"))
    assert detected.dialogue_act == "select_flight"
    assert detected.time_of_day is None
    assert detected.flight_ref is not None and detected.flight_ref.time_of_day == "evening"


# ---------------------------------------------------------------------------
# Paraphrases: questions, changes, cancel, start over
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "topic"),
    [
        ("which one is the fastest?", "duration"),
        ("how long is the flight?", "duration"),
        ("sa zgjat fluturimi?", "duration"),
        ("is it direct?", "direct"),
        ("a ka ndalesa?", "direct"),
        ("when does the evening one land?", "arrival"),
        ("kur mbërrin ai i mbrëmjes?", "arrival"),
        ("how much does it cost?", "price"),
        ("sa kushton?", "price"),
    ],
)
def test_questions_about_listed_flights(message: str, topic: str) -> None:
    detected = _detect(message)
    assert detected.dialogue_act == "ask_about_flights"
    assert detected.question_topic == topic


@pytest.mark.parametrize(
    ("message", "act"),
    [
        ("cancel", "cancel"),
        ("never mind", "cancel"),
        ("anulo", "cancel"),
        ("start over", "new_search"),
        ("let's do a new search", "new_search"),
        ("fillo nga e para", "new_search"),
        ("change dates", "change_dates"),
        ("can we look at another day?", "change_dates"),
        ("ndrysho datën", "change_dates"),
        ("different destination", "change_route"),
        ("somewhere else", "change_route"),
        ("I changed my mind", "change_mind"),
        ("ndryshova mendje", "change_mind"),
    ],
)
def test_conversation_control_paraphrases(message: str, act: str) -> None:
    assert _detect(message).dialogue_act == act


@pytest.mark.parametrize(
    ("message", "shift"),
    [
        ("can we go a day later?", 1),
        ("one day earlier", -1),
        ("two days later please", 2),
        ("the next day", 1),
        ("një ditë më vonë", 1),
        ("dy ditë më herët", -2),
        ("Thanks", None),
    ],
)
def test_relative_date_shifts(message: str, shift: int | None) -> None:
    assert parse_date_shift(message) == shift


def test_flight_status_question_is_left_to_the_status_flow() -> None:
    detected = _detect("is LH001 on time?", TravelSlots(intent="flight_status"))
    assert detected.dialogue_act is None


# ---------------------------------------------------------------------------
# Resolver: never guess
# ---------------------------------------------------------------------------


def test_resolver_reports_ambiguity_instead_of_guessing() -> None:
    state = _state_with_results("")
    resolved = resolve_flight_reference(state, FlightReference(time_of_day="morning", position=None))
    assert resolved.status == "ok"  # one morning flight

    state.flight_search.results.append(
        FlightOption(
            id="LH009",
            origin="TIA",
            destination="FRA",
            departure_time=f"{state.flight_search.date}T09:40",
            arrival_time=f"{state.flight_search.date}T11:55",
        ),
    )
    resolved = resolve_flight_reference(state, FlightReference(time_of_day="morning"))
    assert resolved.status == "ambiguous"
    assert [option.id for option in resolved.candidates] == ["LH001", "LH009"]


@pytest.mark.parametrize(
    ("reference", "status"),
    [
        (FlightReference(flight_id="LH999"), "not_found"),
        (FlightReference(departure_time="23:00"), "not_found"),
        (FlightReference(position=7), "not_found"),
    ],
)
def test_resolver_rejects_references_that_match_nothing(reference: FlightReference, status: str) -> None:
    assert resolve_flight_reference(_state_with_results(""), reference).status == status


def test_resolver_finds_return_leg_ids() -> None:
    state = _state_with_results("")
    state.flight_search.return_results = [
        FlightOption(
            id="LH011",
            origin="FRA",
            destination="TIA",
            departure_time=f"{_date(37)}T07:10",
            arrival_time=f"{_date(37)}T09:25",
        ),
    ]
    resolved = resolve_flight_reference(state, FlightReference(flight_id="LH011"))
    assert (resolved.status, resolved.leg) == ("ok", "return")
    assert resolved.option is not None and resolved.option.id == "LH011"


def test_resolver_picks_the_unique_shortest_flight() -> None:
    state = _state_with_results("")
    day = state.flight_search.date
    state.flight_search.results[1] = FlightOption(
        id="LH002",
        origin="TIA",
        destination="FRA",
        departure_time=f"{day}T12:15",
        arrival_time=f"{day}T14:00",
    )
    resolved = resolve_flight_reference(state, FlightReference(superlative="shortest"))
    assert resolved.status == "ok" and resolved.option is not None
    assert resolved.option.id == "LH002"


# ---------------------------------------------------------------------------
# End to end through the agent loop
# ---------------------------------------------------------------------------


class _Chat:
    def __init__(self) -> None:
        self.store = InMemoryStateStore()
        self.conversation_id: str | None = None
        self.state: AgentState | None = None

    def say(self, message: str) -> str:
        state, reply = run_chat(
            user_message=message,
            trace_id="trace-dialogue",
            conversation_id=self.conversation_id,
            store=self.store,
        )
        self.conversation_id = state.conversation_id
        self.state = state
        return reply

    @property
    def held_flight(self) -> str | None:
        approval = self.state.pending_approval if self.state else None
        return approval["flight"]["id"] if approval else None


@pytest.fixture
def chat() -> _Chat:
    conversation = _Chat()
    reply = conversation.say(f"Find flights from Tirana to Frankfurt on {_date()}")
    assert "Found 3 mock flights" in reply
    return conversation


def test_evening_one_holds_the_evening_flight(chat: _Chat) -> None:
    reply = chat.say("I'll take the evening one")
    assert chat.held_flight == "LH003"
    assert "Booking approval required" in reply


def test_unknown_flight_is_never_booked(chat: _Chat) -> None:
    reply = chat.say("Book LH999")
    assert chat.held_flight is None
    assert "LH999" in reply and "LH001" in reply and "LH003" in reply


def test_switching_flights_replaces_the_held_one(chat: _Chat) -> None:
    chat.say("Book LH002")
    assert chat.held_flight == "LH002"
    chat.say("actually the morning one")
    assert chat.held_flight == "LH001"


def test_question_is_answered_from_the_list_without_searching_again(chat: _Chat) -> None:
    tool_calls = len(chat.state.tool_history)
    reply = chat.say("which one is the fastest?")
    assert len(chat.state.tool_history) == tool_calls
    assert "2h 15m" in reply
    assert chat.held_flight is None


def test_cheapest_books_the_lowest_fare(chat: _Chat) -> None:
    fares = {option.id: option.price for option in chat.state.flight_search.results}
    cheapest = min(fares, key=fares.get)
    chat.say("book the cheapest")
    assert chat.held_flight == cheapest


def test_without_fares_cheapest_is_answered_honestly() -> None:
    state = _state_with_results("book the cheapest")  # schedule-only options: no prices
    resolved = resolve_flight_reference(state, FlightReference(superlative="cheapest"))
    assert resolved.status == "no_prices"


def test_explicit_new_date_searches_again(chat: _Chat) -> None:
    new_day = _date(32)
    reply = chat.say(f"change the date to {new_day}")
    assert f"on {new_day}" in reply
    assert all(option.departure_time.startswith(new_day) for option in chat.state.flight_search.results)


def test_a_day_later_shifts_the_search(chat: _Chat) -> None:
    next_day = _date(31)
    reply = chat.say("can we go a day later?")
    assert chat.state.flight_search.date == next_day
    assert f"on {next_day}" in reply


def test_change_dates_keeps_the_route_and_asks_for_a_date(chat: _Chat) -> None:
    reply = chat.say("change dates")
    assert chat.state.flight_search.results == []
    assert chat.state.flight_search.origin == "TIA"
    assert chat.state.flight_search.destination == "FRA"
    assert "Tirana" in reply and "Frankfurt" in reply


def test_cancel_during_approval_keeps_the_list(chat: _Chat) -> None:
    chat.say("the last one")
    assert chat.held_flight == "LH003"
    reply = chat.say("never mind")
    assert chat.held_flight is None
    assert "nothing has been booked" in reply.lower()
    assert len(chat.state.flight_search.results) == 3


def test_start_over_clears_everything(chat: _Chat) -> None:
    chat.say("the first one")
    reply = chat.say("start over")
    assert chat.held_flight is None
    assert chat.state.flight_search.results == []
    assert chat.state.flight_search.origin is None
    assert "Where would you like to fly" in reply


def test_chosen_flight_marker_does_not_leak_into_the_next_turn(chat: _Chat) -> None:
    chat.say("the evening one")
    chat.say("Thanks")
    assert CHOSEN_FLIGHT_KEY not in chat.state.user_context


def test_albanian_conversation_gets_albanian_replies() -> None:
    conversation = _Chat()
    conversation.say(f"Dua fluturime nga Tirana në Frankfurt më {_date()}")
    reply = conversation.say("sa kushton?")
    assert "Çmimet" in reply and "€" in reply


# ---------------------------------------------------------------------------
# Claude path: the screen is in the prompt, and its output is checked
# ---------------------------------------------------------------------------


class _Block:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _Response:
    def __init__(self, text: str) -> None:
        self.content = [_Block(text)]
        self.usage = None


class _RecordingMessages:
    def __init__(self, text: str) -> None:
        self.text = text
        self.prompts: list[str] = []

    def create(self, **kwargs):
        self.prompts.append(kwargs["messages"][0]["content"])
        return _Response(self.text)


class _FakeClient:
    def __init__(self, text: str) -> None:
        self.messages = _RecordingMessages(text)


def _llm_extract(message: str, payload: str) -> tuple[TravelSlots, str]:
    client = _FakeClient(payload)
    extractor = LlmNluExtractor(
        Settings(nlu_use_mock=False, planner_use_mock=False, anthropic_api_key="test-key"),
        client=client,
    )
    slots = extractor.extract(_state_with_results(message))
    return slots, client.messages.prompts[0]


def test_claude_sees_the_flights_on_screen() -> None:
    payload = (
        '{"intent": "book_flight", "dialogue_act": "select_flight",'
        ' "flight_ref": {"time_of_day": "evening"}, "needs_clarification": false}'
    )
    slots, prompt = _llm_extract("the one after work", payload)
    assert "1. LH001 departs" in prompt and "3. LH003 departs" in prompt
    assert "Booking awaiting approval: none" in prompt
    assert slots.dialogue_act == "select_flight"
    assert slots.flight_ref == FlightReference(time_of_day="evening")


def test_malformed_dialogue_fields_from_claude_keep_the_travel_slots() -> None:
    day = _date(45)
    payload = (
        f'{{"intent": "search_flights", "origin": "TIA", "destination": "MUC", "travel_date": "{day}",'
        ' "dialogue_act": "teleport", "flight_ref": {"position": "soon"}}'
    )
    slots, _prompt = _llm_extract("Tirana to Munich instead", payload)
    assert (slots.origin, slots.destination, slots.travel_date) == ("TIA", "MUC", day)
    assert slots.dialogue_act is None and slots.flight_ref is None


def test_invented_flight_id_from_claude_is_not_booked() -> None:
    state = _state_with_results("book the night owl special")
    resolved = resolve_flight_reference(state, FlightReference(flight_id="LH777"))
    assert resolved.status == "not_found"
    assert resolved.option is None
