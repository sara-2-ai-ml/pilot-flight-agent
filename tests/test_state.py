"""AgentState tests — Phase 1.1–1.2."""

from app.agent.state import (
    AgentState,
    InMemoryStateStore,
    PostgresStateStore,
    create_state_for_turn,
    detect_language,
    get_state_store,
    update_from_user_message,
)
from app.models.agent import Language
from app.models.booking import BookingStatus
from app.models.planning import PlanStatus


def test_agent_state_serializes_to_json() -> None:
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    state.user_message = "Hello"
    state.language = Language.EN
    state.iteration_count = 1

    restored = AgentState.model_validate_json(state.model_dump_json())

    assert restored.conversation_id == "conv1"
    assert restored.trace_id == "trace1"
    assert restored.user_message == "Hello"
    assert restored.language == Language.EN
    assert restored.plan.status == PlanStatus.PENDING
    assert restored.booking.status == BookingStatus.NONE


def test_agent_state_has_expected_defaults() -> None:
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")

    assert state.user_message == ""
    assert state.language == Language.UNKNOWN
    assert state.current_intent is None
    assert state.plan.steps == []
    assert state.flight_search.results == []
    assert state.tool_history == []
    assert state.reflection_history == []
    assert state.pending_approval is None
    assert state.iteration_count == 0
    assert state.llm_call_count == 0
    assert state.token_usage == 0


def test_create_state_for_turn_stores_request_fields() -> None:
    state = create_state_for_turn(
        conversation_id="conv1",
        trace_id="trace1",
        user_message="Find flights TIA to FRA",
    )

    assert state.conversation_id == "conv1"
    assert state.trace_id == "trace1"
    assert state.user_message == "Find flights TIA to FRA"
    assert state.language == Language.EN


def test_update_from_user_message_refreshes_trace_id() -> None:
    state = AgentState.new(conversation_id="conv1", trace_id="trace_old")
    update_from_user_message(
        state,
        user_message="Desha te rezervoj nje fluturim",
        trace_id="trace_new",
    )

    assert state.trace_id == "trace_new"
    assert state.user_message == "Desha te rezervoj nje fluturim"
    assert state.language == Language.SQ


def test_detect_language() -> None:
    assert detect_language("Book a flight to Frankfurt") == Language.EN
    assert detect_language("Desha te rezervoj nje fluturim") == Language.SQ


def test_conversation_language_survives_neutral_and_single_english_follow_ups() -> None:
    state = create_state_for_turn(
        conversation_id="conv-language",
        trace_id="trace1",
        user_message="dua nje fluturim",
    )

    update_from_user_message(state, user_message="Berlin", trace_id="trace2")
    assert state.language == Language.SQ

    update_from_user_message(
        state,
        user_message="I am in Tirana and want to go to Berlin",
        trace_id="trace3",
    )
    assert state.language == Language.SQ

    update_from_user_message(state, user_message="17 October", trace_id="trace4")
    assert state.language == Language.SQ


def test_conversation_language_switches_after_two_consistent_explicit_turns() -> None:
    state = create_state_for_turn(
        conversation_id="conv-language-switch",
        trace_id="trace1",
        user_message="dua nje fluturim",
    )

    update_from_user_message(state, user_message="I want to travel", trace_id="trace2")
    assert state.language == Language.SQ
    update_from_user_message(state, user_message="Book a flight", trace_id="trace3")
    assert state.language == Language.EN


def test_explicit_language_override_is_immediate_and_persistent() -> None:
    state = create_state_for_turn(
        conversation_id="conv-explicit-language",
        trace_id="trace1",
        user_message="hi",
    )

    update_from_user_message(state, user_message="fol shqip", trace_id="trace2")
    assert state.language == Language.SQ
    assert state.user_context["explicit_language"] == "sq"

    update_from_user_message(
        state,
        user_message="I will depart from Greece",
        trace_id="trace3",
    )
    assert state.language == Language.SQ

    update_from_user_message(state, user_message="speak English", trace_id="trace4")
    assert state.language == Language.EN
    assert state.user_context["explicit_language"] == "en"


def test_in_memory_store_persists_session() -> None:
    store = InMemoryStateStore()
    state = create_state_for_turn(
        conversation_id="conv1",
        trace_id="trace1",
        user_message="Hello",
    )
    state.iteration_count = 2

    store.save(state)
    loaded = store.get("conv1")

    assert loaded is not None
    assert loaded.conversation_id == "conv1"
    assert loaded.user_message == "Hello"
    assert loaded.iteration_count == 2


def test_same_conversation_returns_same_state() -> None:
    store = InMemoryStateStore()

    first = create_state_for_turn(
        conversation_id="conv1",
        trace_id="trace1",
        user_message="First message",
    )
    store.save(first)

    loaded = store.get("conv1")
    assert loaded is not None
    assert loaded.conversation_id == first.conversation_id
    assert loaded.user_message == "First message"


def test_store_get_returns_none_for_unknown_conversation() -> None:
    store = InMemoryStateStore()
    assert store.get("missing") is None


def test_store_get_returns_copy_not_shared_reference() -> None:
    store = InMemoryStateStore()
    state = create_state_for_turn(
        conversation_id="conv1",
        trace_id="trace1",
        user_message="Hello",
    )
    store.save(state)

    loaded = store.get("conv1")
    assert loaded is not None
    loaded.user_message = "Changed"

    reloaded = store.get("conv1")
    assert reloaded is not None
    assert reloaded.user_message == "Hello"


def test_get_state_store_returns_singleton() -> None:
    get_state_store().clear()
    assert get_state_store() is get_state_store()


def test_postgres_store_survives_reinstantiation(tmp_path) -> None:
    state = create_state_for_turn(
        conversation_id="persistent-conv",
        trace_id="trace1",
        user_message="Hello",
    )
    PostgresStateStore().save(state)

    restored = PostgresStateStore().get("persistent-conv")

    assert restored == state


def test_postgres_store_round_trip_preserves_full_agent_state(tmp_path) -> None:
    from app.models.agent import EvaluationStatus, ReflectionRecord, ToolCallRecord
    from app.models.flight import FlightOption, FlightStatusInfo
    from app.models.planning import Plan, PlanStep, StepStatus, Worker

    state = create_state_for_turn(
        conversation_id="full-state",
        trace_id="trace-full",
        user_message="Book LH400",
    )
    state.current_intent = "book_flight"
    state.user_context = {"awaiting": "preferences"}
    state.plan = Plan(
        goal="Book a flight",
        steps=[
            PlanStep(
                id="search",
                worker=Worker.FLIGHT,
                action="search_flights",
                status=StepStatus.COMPLETED,
            ),
        ],
    )
    state.flight_search.results = [
        FlightOption(
            id="LH400",
            origin="FRA",
            destination="JFK",
            departure_time="2027-09-15T10:00",
            arrival_time="2027-09-15T13:30",
        ),
    ]
    state.flight_search.last_status = FlightStatusInfo(
        flight_number="LH400",
        date="2027-09-15",
        status="On Time",
    )
    state.pending_approval = {"action": "create_booking", "step_id": "booking"}
    state.tool_history = [
        ToolCallRecord(tool="flight", action="search_flights", status="completed"),
    ]
    state.reflection_history = [ReflectionRecord(status=EvaluationStatus.CONTINUE)]
    state.iteration_count = 3
    state.llm_call_count = 1
    state.token_usage = 42
    state.step_retry_counts = {"search": 1}
    state.replan_count = 1
    state.pending_question = "Continue?"
    store = PostgresStateStore()

    store.save(state)
    restored = store.get(state.conversation_id)

    assert restored == state


def test_postgres_store_clear_removes_persisted_state(tmp_path) -> None:
    store = PostgresStateStore()
    state = AgentState.new(conversation_id="clear-me", trace_id="trace")
    store.save(state)

    store.clear()

    assert store.get("clear-me") is None


def test_two_postgres_store_instances_share_conversation_state(tmp_path) -> None:
    writer = PostgresStateStore()
    reader = PostgresStateStore()
    state = AgentState.new(conversation_id="shared-conv", trace_id="trace")
    state.user_message = "Shared state"

    writer.save(state)

    assert reader.get("shared-conv") == state


def test_in_memory_store_remains_available_for_injected_tests() -> None:
    store = InMemoryStateStore()
    state = AgentState.new(conversation_id="memory", trace_id="trace")

    store.save(state)

    assert store.get("memory") == state


def test_detect_language_ignores_albanian_letters_inside_english_words() -> None:
    from app.agent.state import detect_language
    from app.models.agent import Language

    # "nje" inside a town name and "per" inside "perfect" are not Albanian words.
    assert detect_language("Flights from Lushnje to Rome on 2027-03-15") == Language.EN
    assert detect_language("perfect, book it") == Language.EN
    assert detect_language("fluturime nga Lushnja per Rome") == Language.SQ
    assert detect_language("Rezervoje") == Language.SQ
