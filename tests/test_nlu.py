"""NLU tests — natural language slot extraction."""

from unittest.mock import MagicMock
from datetime import date

import pytest

from app.agent.nlu import (
    LlmNluExtractor,
    MockNluExtractor,
    NluError,
    apply_travel_slots,
    clarification_message_for_slots,
    enrich_travel_slots,
    extract_travel_slots,
    get_nlu_extractor,
    parse_travel_slots_payload,
)
from app.models.nlu import TravelSlots
from app.agent.state import AgentState
from app.config import Settings
from app.core import clock
from app.models.agent import Language


def _state(message: str, *, language: Language = Language.EN) -> AgentState:
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    state.user_message = message
    state.language = language
    return state


@pytest.fixture
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> date:
    current = date(2026, 9, 17)
    clock.freeze_today(current)
    return current


@pytest.mark.parametrize("raw", ["2026-09-16", "September 16"])
def test_past_date_is_rejected_and_route_is_preserved(
    raw: str,
    fixed_today: date,
) -> None:
    state = _state(raw)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"
    state.flight_search.date = "2026-10-20"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date is None
    assert slots.needs_clarification is True
    assert "passed" in (slots.clarification_message or "").lower()
    assert slots.origin == "TIA"
    assert slots.destination == "BER"
    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "BER"
    assert state.flight_search.date is None


def test_today_is_accepted(fixed_today: date) -> None:
    state = _state("2026-09-17")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date == "2026-09-17"
    assert slots.needs_clarification is False


@pytest.mark.parametrize("raw", ["2026-09-18", "September 18"])
def test_future_date_is_accepted(raw: str, fixed_today: date) -> None:
    state = _state(raw)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date == "2026-09-18"
    assert slots.needs_clarification is False


def test_yearless_month_long_gone_means_next_year(fixed_today: date) -> None:
    # Said in September, "March 4" can only mean next March.
    state = _state("March 4")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date == "2027-03-04"


def test_yearless_date_a_few_days_ago_still_asks(fixed_today: date) -> None:
    state = _state("September 12")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date is None
    assert "passed" in (slots.clarification_message or "").lower()


@pytest.mark.parametrize("raw", ["03/04", "3-4"])
def test_ambiguous_numeric_month_day_asks_for_unambiguous_date(
    raw: str,
    fixed_today: date,
) -> None:
    state = _state(raw)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.travel_date is None
    assert slots.needs_clarification is True
    assert "spell out the month" in (slots.clarification_message or "").lower()
    assert slots.origin == "TIA"
    assert slots.destination == "BER"


def test_mock_nlu_asks_on_greeting() -> None:
    state = _state("hi")
    slots = MockNluExtractor().extract(state)

    assert slots.needs_clarification is True
    assert slots.origin is None
    message = clarification_message_for_slots(
        state,
        slots,
        settings=Settings(nlu_use_mock=True),
    )
    assert "flying from" in message.lower() or "Where" in message
    assert "TIA" not in message


def test_mock_nlu_asks_on_vague_ticket_request() -> None:
    state = _state("i want a ticket")
    slots = MockNluExtractor().extract(state)

    assert slots.needs_clarification is True
    message = clarification_message_for_slots(
        state,
        slots,
        settings=Settings(nlu_use_mock=True),
    )
    assert message
    assert "TIA" not in message


def test_mock_nlu_extracts_iata_route() -> None:
    slots = MockNluExtractor().extract(_state("Find flights TIA to FRA on 2027-09-15"))

    assert slots.needs_clarification is False
    assert slots.origin == "TIA"
    assert slots.destination == "FRA"
    assert slots.travel_date == "2027-09-15"


def test_mock_nlu_recognizes_flight_status_without_route() -> None:
    state = _state("What is the status of flight LH400 on 2027-09-15?")

    slots = MockNluExtractor().extract(state)

    assert slots.intent == "flight_status"
    assert slots.travel_date == "2027-09-15"
    assert slots.needs_clarification is False
    assert slots.origin is None
    assert slots.destination is None


def test_status_with_flight_number_bypasses_route_clarification() -> None:
    from app.agent.nlu import should_apply_nlu_clarification

    state = _state("Is LH400 on time?")
    slots = MockNluExtractor().extract(state)

    assert should_apply_nlu_clarification(state, slots) is False


def test_mock_nlu_extracts_city_names() -> None:
    slots = MockNluExtractor().extract(_state("Flights from Tirana to Frankfurt"))

    assert slots.needs_clarification is False
    assert slots.origin == "TIA"
    assert slots.destination == "FRA"


def test_mock_nlu_extracts_albanian_tirana_to_rome() -> None:
    slots = MockNluExtractor().extract(_state("dua një fluturim nga Tirana në Romë"))

    assert slots.intent == "book_flight"
    assert slots.origin == "TIA"
    assert slots.destination == "FCO"


def test_follow_up_named_month_dates_merge_stored_route_and_ask_only_date_meaning() -> None:
    from app.agent.nlu import should_apply_nlu_clarification

    state = _state("muaji tetor data 15 17", language=Language.SQ)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "FCO"
    state.current_intent = "book_flight"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.origin == "TIA"
    assert slots.destination == "FCO"
    assert slots.travel_date is not None and slots.travel_date.endswith("-10-15")
    assert slots.return_date is not None and slots.return_date.endswith("-10-17")
    assert slots.needs_clarification is True
    assert "nisje" in (slots.clarification_message or "").lower()
    assert "kthim" in (slots.clarification_message or "").lower()
    assert should_apply_nlu_clarification(state, slots) is True


def test_round_trip_context_accepts_two_named_month_days() -> None:
    state = _state("October 15 17")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "FCO"
    state.flight_search.trip_type = "round_trip"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.origin == "TIA"
    assert slots.destination == "FCO"
    assert slots.travel_date is not None and slots.travel_date.endswith("-10-15")
    assert slots.return_date is not None and slots.return_date.endswith("-10-17")
    assert slots.needs_clarification is False


def test_explicit_follow_up_route_replaces_stored_route() -> None:
    state = _state("actually from Frankfurt to Brussels on 2026-10-15")
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "FCO"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.origin == "FRA"
    assert slots.destination == "BRU"
    assert slots.travel_date == "2026-10-15"


def test_mock_nlu_resolves_typo_tolerant_city_in_pending_destination_context() -> None:
    state = _state("bercelona", language=Language.SQ)
    state.user_context["destination_region"] = "Spain"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True, planner_use_mock=True))

    assert slots.destination == "BCN"
    assert slots.origin is None


def test_known_accented_city_beats_unrelated_approximate_city() -> None:
    state = _state("dua te shkoj ne Durrës", language=Language.SQ)

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.destination == "TIA"


def test_low_confidence_location_is_not_forced_to_nearest_city() -> None:
    state = _state("I want to go to Darlington")

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.destination is None


def test_country_level_origin_preserves_destination_without_guessing_airport() -> None:
    state = _state("I will depart from Greece", language=Language.SQ)
    state.flight_search.destination = "BCN"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True, planner_use_mock=True))

    assert slots.origin is None
    assert slots.destination == "BCN"
    assert state.user_context["origin_region"] == "Greece"


@pytest.mark.parametrize(
    ("message", "expected_field", "expected_value"),
    [
        ("17 October", "travel_date", "2026-10-17"),
        ("Berlin", "destination", "BER"),
        ("2 passengers", "passengers", 2),
        ("morning", "time_of_day", "morning"),
    ],
)
def test_partial_follow_ups_merge_existing_route(
    message: str,
    expected_field: str,
    expected_value: object,
) -> None:
    state = _state(message, language=Language.SQ)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = None if expected_field == "destination" else "FCO"

    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.origin == "TIA"
    assert slots.destination == ("BER" if expected_field == "destination" else "FCO")
    assert getattr(slots, expected_field) == expected_value


def test_llm_sparse_preference_follow_up_merges_route_and_discards_wrong_language_prompt() -> None:
    mock_client = MagicMock()
    mock_client.messages.create.return_value = MagicMock(
        content=[
            MagicMock(
                type="text",
                text=(
                    '{"intent":"book_flight","origin":null,"destination":null,'
                    '"time_of_day":"morning","needs_clarification":true,'
                    '"clarification_message":"Where would you like to fly from and to?"}'
                ),
            ),
        ],
    )
    state = _state("në mëngjes", language=Language.SQ)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "BER"
    state.flight_search.date = "2026-10-17"

    slots = extract_travel_slots(
        state,
        extractor=LlmNluExtractor(
            settings=Settings(anthropic_api_key="test-key", nlu_use_mock=False),
            client=mock_client,
        ),
    )

    assert slots.origin == "TIA"
    assert slots.destination == "BER"
    assert slots.needs_clarification is False
    assert slots.clarification_message is None


def test_mock_nlu_albanian_clarification_message() -> None:
    state = _state("pershendetje", language=Language.SQ)
    slots = MockNluExtractor().extract(state)
    message = clarification_message_for_slots(
        state,
        slots,
        settings=Settings(nlu_use_mock=True),
    )

    assert slots.needs_clarification is True
    assert "Ku" in message or "Nga" in message
    assert "TIA" not in message


def test_apply_travel_slots_updates_state() -> None:
    state = _state("ignored")
    slots = parse_travel_slots_payload(
        {
            "intent": "search_flights",
            "origin": "TIA",
            "destination": "FRA",
            "travel_date": "2027-09-15",
            "needs_clarification": False,
        }
    )

    apply_travel_slots(state, slots)

    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "FRA"
    assert state.flight_search.date == "2027-09-15"
    assert state.current_intent == "search_flights"


def test_llm_nlu_parses_structured_response() -> None:
    mock_client = MagicMock()
    mock_block = MagicMock(
        type="text",
        text=(
            '{"intent":"search_flights","origin":"TIA","destination":"FRA",'
            '"travel_date":"2027-09-15","needs_clarification":false,'
            '"clarification_message":null}'
        ),
    )
    mock_client.messages.create.return_value = MagicMock(content=[mock_block])

    extractor = LlmNluExtractor(
        settings=Settings(anthropic_api_key="test-key", nlu_use_mock=False),
        client=mock_client,
    )
    state = _state("I need to get from Tirana to Frankfurt mid September")

    slots = extractor.extract(state)

    assert slots.origin == "TIA"
    assert slots.destination == "FRA"
    assert slots.needs_clarification is False
    assert state.llm_call_count == 1
    mock_client.messages.create.assert_called_once()


def test_llm_nlu_asks_when_route_missing() -> None:
    mock_client = MagicMock()
    mock_block = MagicMock(
        type="text",
        text=(
            '{"intent":"greeting","origin":null,"destination":null,'
            '"travel_date":null,"needs_clarification":true,'
            '"clarification_message":"Where would you like to go?"}'
        ),
    )
    mock_client.messages.create.return_value = MagicMock(content=[mock_block])

    extractor = LlmNluExtractor(
        settings=Settings(anthropic_api_key="test-key", nlu_use_mock=False),
        client=mock_client,
    )
    slots = extractor.extract(_state("hello there"))

    assert slots.needs_clarification is True
    assert slots.clarification_message == "Where would you like to go?"


def test_llm_follow_up_merges_known_route_and_clears_stale_route_clarification() -> None:
    mock_client = MagicMock()
    mock_block = MagicMock(
        type="text",
        text=(
            '{"intent":"book_flight","origin":null,"destination":null,'
            '"travel_date":"2026-10-15","needs_clarification":true,'
            '"clarification_message":"Where would you like to fly from and to?"}'
        ),
    )
    mock_client.messages.create.return_value = MagicMock(content=[mock_block])
    extractor = LlmNluExtractor(
        settings=Settings(anthropic_api_key="test-key", nlu_use_mock=False),
        client=mock_client,
    )
    state = _state("muaji tetor data 15", language=Language.SQ)
    state.flight_search.origin = "TIA"
    state.flight_search.destination = "FCO"

    slots = extract_travel_slots(state, extractor=extractor)

    assert slots.origin == "TIA"
    assert slots.destination == "FCO"
    assert slots.travel_date == "2026-10-15"
    assert slots.needs_clarification is False
    prompt = mock_client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "Known origin: TIA" in prompt
    assert "Known destination: FCO" in prompt


def test_get_nlu_extractor_uses_mock_by_default() -> None:
    extractor = get_nlu_extractor(settings=Settings(nlu_use_mock=True))

    assert isinstance(extractor, MockNluExtractor)


def test_get_nlu_extractor_requires_api_key_for_llm() -> None:
    with pytest.raises(NluError, match="ANTHROPIC_API_KEY"):
        get_nlu_extractor(settings=Settings(nlu_use_mock=False, anthropic_api_key=None))


def test_should_apply_nlu_clarification_when_route_missing() -> None:
    from app.agent.nlu import should_apply_nlu_clarification
    from app.agent.state import AgentState
    from app.models.nlu import TravelSlots

    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    slots = TravelSlots(intent="greeting", needs_clarification=False)

    assert should_apply_nlu_clarification(state, slots) is True


def test_extract_travel_slots_integration() -> None:
    state = _state("hi")
    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.needs_clarification is True


def test_enrich_travel_slots_fills_partial_destination() -> None:
    state = _state("i want to go to tirana")
    generic = TravelSlots(needs_clarification=True)

    enriched = enrich_travel_slots(state, generic)

    assert enriched.destination == "TIA"
    assert enriched.origin is None
    assert enriched.needs_clarification is True


def test_clarification_prefers_partial_route_over_generic_llm_message() -> None:
    state = _state("i want to go to belgium")
    slots = TravelSlots(needs_clarification=True)

    message = clarification_message_for_slots(
        state,
        slots,
        settings=Settings(nlu_use_mock=True),
    )

    assert "Brussels" in message or "flying from" in message.lower()
    assert "TIA to FRA" not in message
    assert "2025-" not in message


def test_extract_travel_slots_partial_destination_tirana() -> None:
    state = _state("i want to go to tirana")
    slots = extract_travel_slots(state, settings=Settings(nlu_use_mock=True))

    assert slots.destination == "TIA"
    assert slots.needs_clarification is True
    message = clarification_message_for_slots(
        state,
        slots,
        settings=Settings(nlu_use_mock=True),
    )
    assert "TIA" not in message
    assert "flying from" in message.lower() or "Tirana" in message
