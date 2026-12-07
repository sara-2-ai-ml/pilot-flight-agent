"""Europe-only coverage, nearest airports, and sensible replies to off-topic messages.

Built from real conversations that went wrong: "dua te vete ne lushnje", "ku je ti",
"ballsh" as an answer, "toronto", "rome" after a cancelled trip.
"""

from datetime import date
from zoneinfo import ZoneInfo

import pytest

from app.agent.coverage import apply_coverage
from app.agent.loop import run_chat
from app.agent.state import AgentState, InMemoryStateStore, Language
from app.config import Settings
from app.core import clock
from app.core.europe_airports import (
    CITY_ALIASES,
    EUROPE_AIRPORTS,
    TOWNS_WITHOUT_AIRPORT,
    distinct_towns,
    find_outside_europe_place,
    nearest_airport_for_town,
)
from app.models.nlu import TravelSlots

SETTINGS = Settings(nlu_use_mock=True, planner_use_mock=True, flight_api_use_mock=True)


@pytest.fixture(autouse=True)
def _today() -> None:
    clock.freeze_today(date(2026, 12, 7))


def _chat(messages: list[str]) -> list[tuple[AgentState, str]]:
    store = InMemoryStateStore()
    out = []
    for index, message in enumerate(messages):
        out.append(
            run_chat(
                user_message=message,
                trace_id=f"t{index}",
                conversation_id="conv-coverage",
                settings=SETTINGS,
                store=store,
            )
        )
    return out


def _state(message: str, language: Language = Language.SQ) -> AgentState:
    state = AgentState.new(conversation_id="c", trace_id="t")
    state.user_message = message
    state.language = language
    return state


# -- the data ----------------------------------------------------------------


def test_every_airport_has_a_real_time_zone_and_every_name_points_to_one() -> None:
    for airport in EUROPE_AIRPORTS.values():
        ZoneInfo(airport.tz)
    assert all(code in EUROPE_AIRPORTS for code in CITY_ALIASES.values())
    assert all(entry[2] in EUROPE_AIRPORTS for entry in TOWNS_WITHOUT_AIRPORT.values())
    assert not set(CITY_ALIASES) & set(TOWNS_WITHOUT_AIRPORT)


def test_only_europe_is_covered() -> None:
    for code in ("JFK", "YYZ", "DXB", "LAX"):
        assert code not in EUROPE_AIRPORTS


@pytest.mark.parametrize(
    ("town", "airport"),
    [("Lushnjë", "TIA"), ("ballshi", "TIA"), ("Vlorë", "TIA"), ("Prizren", "PRN"), ("Tetovë", "SKP"), ("Oxford", "LHR")],
)
def test_towns_map_to_the_airport_people_use(town: str, airport: str) -> None:
    nearest = nearest_airport_for_town(town)
    assert nearest is not None and nearest.airport == airport
    assert 0 < nearest.distance_km < 200


def test_same_town_in_two_forms_counts_once() -> None:
    assert distinct_towns(["ballsh", "ballshi", "lushnje"]) == ["ballsh", "lushnje"]


def test_mars_is_march_not_a_planet() -> None:
    assert find_outside_europe_place("dua te shkoj ne mars") is None
    assert find_outside_europe_place("nga tirana ne toronto") == "Toronto"


# -- coverage on understood slots (the shape Claude returns) ------------------


def test_non_european_airport_from_claude_is_dropped_with_a_clear_reply() -> None:
    state = _state("nga Tirana ne Toronto")
    slots = TravelSlots(origin="TIA", destination="YYZ", destination_place="Toronto")

    result = apply_coverage(state, slots)

    assert result.slots.origin == "TIA"
    assert result.slots.destination is None
    assert result.outside_side == "destination"
    assert "brenda Evropës" in (result.reply or "") and "Toronto" in (result.reply or "")


def test_outside_place_without_a_code_still_gets_the_europe_reply() -> None:
    state = _state("I want to fly to Dubai", Language.EN)
    result = apply_coverage(state, TravelSlots(outside_europe_place="Dubai"))
    assert "within Europe" in (result.reply or "") and "Dubai" in (result.reply or "")


def test_town_only_claude_knows_gets_an_honest_note_without_distance() -> None:
    state = _state("from Bad Kissingen to Rome", Language.EN)
    slots = TravelSlots(
        origin="FRA", destination="FCO", origin_place="Bad Kissingen", origin_has_no_airport=True
    )

    result = apply_coverage(state, slots)

    assert result.reply is None
    assert result.notes == ["Bad Kissingen has no airport, so I'm using the nearest one: Frankfurt."]


def test_nearest_airport_is_explained_once_per_conversation() -> None:
    state = _state("nga Lushnja ne Rome")
    slots = TravelSlots(origin="TIA", destination="FCO")
    first = apply_coverage(state, slots)
    state.user_message = "nga Lushnja ne Rome me 20 janar"
    second = apply_coverage(state, slots)

    assert first.notes and "Lushnja nuk ka aeroport" in first.notes[0] and "km" in first.notes[0]
    assert second.notes == []


# -- whole conversations (rules mode: no Claude needed) ------------------------


def test_town_without_airport_is_explained_in_the_reply() -> None:
    (_state1, reply), = _chat(["dua te vete ne lushnje"])
    assert reply.startswith("Lushnje nuk ka aeroport")
    assert "Tiranë" in reply
    assert "Nga do të niseni?" in reply


def test_off_topic_question_gets_an_honest_answer_and_keeps_the_trip() -> None:
    results = _chat(["dua te vete ne lushnje", "ku je ti"])
    state, reply = results[-1]
    assert reply.startswith("Jam Pilot, asistent virtual")
    assert "nga do të nisesh" in reply
    assert state.flight_search.destination == "TIA"  # nothing was thrown away


def test_off_topic_in_english_after_results() -> None:
    results = _chat(["flights from Oxford to Lisbon on 2027-01-15", "where are you?"])
    assert results[0][0].flight_search.results
    assert results[1][1].startswith("I'm Pilot, a virtual assistant")


def test_two_towns_with_the_same_airport_are_explained() -> None:
    results = _chat(["dua te vete ne lushnje", "nga ballshi"])
    reply = results[-1][1]
    assert "Ballshi dhe Lushnje përdorin të njëjtin aeroport (Tiranë)" in reply


def test_outside_europe_destination_is_refused_and_cleared() -> None:
    results = _chat(["nga Tirana ne Rome me 20 janar", "jo, ne Toronto"])
    state, reply = results[-1]
    assert "vetëm fluturime brenda Evropës" in reply and "Toronto" in reply
    assert state.flight_search.destination is None
    assert state.flight_search.origin == "TIA"
    assert not state.flight_search.results


def test_bare_place_after_where_from_is_the_origin() -> None:
    results = _chat(["dua te shkoj ne Rome", "Durres"])
    state, _reply = results[-1]
    assert state.flight_search.origin == "TIA"
    assert state.flight_search.destination == "FCO"


def test_tomorrow_in_albanian_and_next_years_month() -> None:
    results = _chat(["nga Tirana ne Rome neser"])
    assert results[-1][0].flight_search.date == "2026-12-08"
    results = _chat(["nga Prizreni ne Vjene me 20 janar"])
    state, reply = results[-1]
    assert state.flight_search.date == "2027-01-20"
    assert "Prizreni nuk ka aeroport" in reply
    assert "Prishtinë → Vjenë" in reply


# -- Claude path: history in the prompt, cut-off replies never shown ----------


class _Block:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _Response:
    def __init__(self, text: str, stop_reason: str = "end_turn") -> None:
        self.content = [_Block(text)]
        self.stop_reason = stop_reason
        self.usage = None


class _ScriptedMessages:
    def __init__(self, replies: list[_Response]) -> None:
        self.replies = replies
        self.prompts: list[str] = []

    def create(self, **kwargs):
        self.prompts.append(kwargs["messages"][0]["content"])
        return self.replies.pop(0)


def test_nlu_and_phrasing_prompts_include_the_recent_conversation() -> None:
    from app.agent.conversational_prompts import LlmConversationalPromptGenerator
    from app.agent.nlu import LlmNluExtractor

    state = _state("toronto")
    state.record_message("user", "dua te shkoj ne mars")
    state.record_message("agent", "Nga cili qytet do të nisesh?")
    settings = Settings(anthropic_api_key="test", nlu_use_mock=False)

    nlu_messages = _ScriptedMessages([_Response('{"intent": "search_flights", "outside_europe_place": "Toronto"}')])
    extractor = LlmNluExtractor(settings)
    extractor._client.messages = nlu_messages  # type: ignore[attr-defined]
    slots = extractor.extract(state)

    phrasing_messages = _ScriptedMessages([_Response("Mirë!")])
    generator = LlmConversationalPromptGenerator(settings)
    generator._client.messages = phrasing_messages  # type: ignore[attr-defined]
    generator.generate(state, situation="no_travel_info")

    assert slots.outside_europe_place == "Toronto"
    for prompt in (nlu_messages.prompts[0], phrasing_messages.prompts[0]):
        assert "Recent conversation" in prompt
        assert "Customer: dua te shkoj ne mars" in prompt
        assert "Pilot: Nga cili qytet do të nisesh?" in prompt


def test_a_reply_cut_off_by_max_tokens_is_never_shown() -> None:
    from app.agent.conversational_prompts import LlmConversationalPromptGenerator

    state = _state("toronto")
    generator = LlmConversationalPromptGenerator(Settings(anthropic_api_key="test"))
    generator._client.messages = _ScriptedMessages([_Response("Shumë mirë, Toronto është zgjedhje e shkëlqyer! Nga cili", "max_tokens")])  # type: ignore[attr-defined]

    reply = generator.generate(state, situation="missing_origin", destination="FCO")

    assert "Nga cili" not in reply
    assert reply.endswith("?")


# -- speed: fast model, cached prompt, fallback when the fast model is missing -----


def test_understanding_uses_the_fast_model_with_a_cached_prompt() -> None:
    from app.agent.nlu import LlmNluExtractor

    seen: list[dict] = []

    class _Messages:
        def create(self, **kwargs):
            seen.append(kwargs)
            return _Response('{"intent": "search_flights", "destination": "FCO"}')

    extractor = LlmNluExtractor(Settings(anthropic_api_key="test", anthropic_model="big", anthropic_fast_model="small"))
    extractor._client.messages = _Messages()  # type: ignore[attr-defined]
    slots = extractor.extract(_state("dua te shkoj ne Rome"))

    assert slots.destination == "FCO"
    assert seen[0]["model"] == "small"
    assert seen[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "Today: 2026-12-07" in seen[0]["messages"][0]["content"]


def test_missing_fast_model_falls_back_to_the_main_model() -> None:
    import anthropic
    import httpx

    from app.core import claude

    calls: list[str] = []

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs["model"])
            if kwargs["model"] == "gone-fast":
                request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
                raise anthropic.NotFoundError("model not found", response=httpx.Response(404, request=request), body=None)
            return _Response("ok")

    class _Client:
        messages = _Messages()

    settings = Settings(anthropic_api_key="test", anthropic_model="main", anthropic_fast_model="gone-fast")
    for _ in range(2):
        claude.create_message(_Client(), settings, component="phrasing", system="s", user_prompt="u", max_tokens=10, fast=True)

    assert calls == ["gone-fast", "main", "main"]  # remembered after the first 404
    claude._unavailable_models.discard("gone-fast")


def test_simple_questions_do_not_call_claude() -> None:
    from app.agent.conversational_prompts import generate_agent_message

    state = _state("Rome")
    settings = Settings(anthropic_api_key="test", nlu_use_mock=False)
    reply = generate_agent_message(state, "missing_date", origin="TIA", destination="FCO", settings=settings)
    assert reply == "Mirë — Tiranë → Romë. Cila datë ju përshtatet?"


# -- a country alone asks "which city?"; one-airport countries don't ------------


def test_country_alone_asks_which_city_with_choices() -> None:
    results = _chat(["nga Tirana, dua te shkoj ne greqi neser"])
    state, reply = results[-1]
    assert reply == "Cilin qytet në Greqi: Athinë, Selanik apo Korfuz?"
    assert state.flight_search.destination is None
    assert state.flight_search.origin == "TIA"


def test_claude_guessing_athens_for_greece_is_overruled() -> None:
    from app.agent.nlu import enrich_travel_slots

    state = _state("dua te shkoj ne Greqi")
    slots = TravelSlots(destination="ATH", destination_place="Greqi")
    enriched = enrich_travel_slots(state, slots)
    assert enriched.destination is None
    assert state.user_context["destination_region"] == "Greece"


def test_country_with_one_airport_needs_no_question() -> None:
    results = _chat(["nga Malta ne Shqiperi me 20 janar"])
    state, _reply = results[-1]
    assert (state.flight_search.origin, state.flight_search.destination) == ("MLA", "TIA")


# -- after cancelling, a new route is a new trip --------------------------------


def test_new_route_after_cancel_starts_a_fresh_trip() -> None:
    from app.agent.approval_flow import cancel_pending_approval

    store = InMemoryStateStore()

    def say(message: str, index: int) -> tuple[AgentState, str]:
        return run_chat(user_message=message, trace_id=f"t{index}", conversation_id="conv-fresh", settings=SETTINGS, store=store)

    say("Find flights from FCO to BRU on 2026-12-15 one-way for 1 passenger(s).", 0)
    state, _ = say("Book LH001 for Ana Krasniqi", 1)
    assert state.pending_approval is not None
    reply, _ok = cancel_pending_approval(state)
    store.save(state)
    assert reply.startswith("Booking request cancelled.")

    state, reply = say("rome", 2)

    assert "same airport" not in reply and "njëjti aeroport" not in reply
    assert state.flight_search.destination == "FCO"
    assert state.flight_search.origin is None  # BRU/FCO from the old trip are gone
    assert state.flight_search.date is None
    assert not state.flight_search.results


def test_picking_another_listed_flight_after_cancel_keeps_the_trip() -> None:
    from app.agent.approval_flow import cancel_pending_approval

    store = InMemoryStateStore()

    def say(message: str, index: int) -> tuple[AgentState, str]:
        return run_chat(user_message=message, trace_id=f"t{index}", conversation_id="conv-keep", settings=SETTINGS, store=store)

    say("Find flights from TIA to FCO on 2026-12-15 one-way for 1 passenger(s).", 0)
    state, _ = say("Book LH001 for Ana Krasniqi", 1)
    cancel_pending_approval(state)
    store.save(state)

    state, _reply = say("the evening one for Ana Krasniqi", 2)

    assert (state.flight_search.origin, state.flight_search.destination) == ("TIA", "FCO")
    assert state.pending_approval is not None
