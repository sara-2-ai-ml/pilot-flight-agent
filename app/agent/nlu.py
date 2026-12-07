"""Natural language understanding — extract travel slots from user messages."""

from __future__ import annotations

import os
import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher

from typing import Any, Protocol

import anthropic
from pydantic import ValidationError

from app.core import clock
from app.core.claude import DailyBudgetReached, create_message
from app.core.europe_airports import (
    CITY_ALIASES,
    COUNTRY_ALIASES,
    country_for,
    main_cities,
    EUROPE_AIRPORTS,
    TOWNS_WITHOUT_AIRPORT,
    distinct_towns,
    find_towns_in_text,
    nearest_airport_for_town,
)
from app.agent.conversation import is_complaint_intent
from app.agent.state import AgentState
from app.agent.travel_details import (
    apply_travel_detail_slots,
    parse_cabin_class,
    parse_passengers,
    parse_return_date,
    parse_time_of_day,
    parse_trip_type,
)
from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.tracing import trace_span
from app.core.turn_insights import note_fallback, note_understanding
from app.models.agent import Language
from app.models.nlu import TravelSlots
from app.models.planning import PlanStatus
from app.agent.planning import PlanningError, extract_json_object
from app.tools.flight_service import parse_flight_number, parse_route, parse_travel_date

NLU_SYSTEM_PROMPT = """You are the NLU module for Pilot Flight Agent, a flight concierge.
Return ONLY valid JSON. No markdown, no explanation.

Schema:
{
  "intent": "search_flights" | "book_flight" | "flight_status" | "greeting" | "other",
  "origin": "3-letter IATA code or null",
  "destination": "3-letter IATA code or null",
  "travel_date": "YYYY-MM-DD or null",
  "trip_type": "one_way" | "round_trip" | null,
  "return_date": "YYYY-MM-DD or null",
  "passengers": integer or null,
  "time_of_day": "morning" | "afternoon" | "evening" | null,
  "airline_preference": "2-letter airline code or null",
  "cabin_class": "economy" | "premium_economy" | "business" | "first" | null,
  "needs_clarification": boolean,
  "clarification_message": "string or null",
  "dialogue_act": "select_flight" | "ask_about_flights" | "change_mind" | "change_dates"
                  | "change_route" | "cancel" | "new_search" | "provide_passengers" | null,
  "flight_ref": {
    "flight_id": "flight id exactly as listed on screen, or null",
    "position": "1-based position in the on-screen list, -1 for the last one, or null",
    "time_of_day": "morning" | "afternoon" | "evening" | null,
    "departure_time": "HH:MM (or HH when only the hour is said), or null",
    "superlative": "earliest" | "latest" | "shortest" | "longest" | "cheapest" | null,
    "leg": "outbound" | "return" | null
  } | null,
  "question_topic": "duration" | "arrival" | "departure" | "direct" | "price" | "general" | null,
  "date_shift_days": "integer like 1 for 'a day later', -2 for 'two days earlier', or null",
  "passenger_names": ["full name exactly as the user wrote it", "..."],
  "origin_place": "the origin place exactly as the user named it, or null",
  "destination_place": "the destination place exactly as the user named it, or null",
  "origin_has_no_airport": boolean,
  "destination_has_no_airport": boolean,
  "outside_europe_place": "a place OUTSIDE Europe the user wants to fly from/to, or null"
}

Output: return ONE compact JSON object containing ONLY the keys that have a value. Leave out every
key that would be null, false or an empty list — they default to that. Example for "flights to Rome
tomorrow": {"intent": "search_flights", "destination": "FCO", "travel_date": "<tomorrow as YYYY-MM-DD>",
"needs_clarification": true, "destination_place": "Rome"}
Resolve relative dates ("nesër", "next Friday", "20 janar") from the "Today" line in the user prompt;
a day/month without a year means its next occurrence.

Rules:
- Extract structured slots only. Prefer null over guessing airport codes.
- The user prompt may include known conversation slots. Preserve them when the current message
  only supplies missing information; replace them only when the user explicitly changes them.
- Map cities to IATA internally: Tirana→TIA, Frankfurt→FRA, Athens→ATH, Brussels→BRU, etc.
- A COUNTRY alone ("Greqi", "to Italy") is not an airport: leave that origin/destination null, put the
  country name in <side>_place and set needs_clarification=true — Pilot will ask which city.
- Pilot covers flights INSIDE EUROPE only (EU, UK, Switzerland, Norway, Iceland, the Western Balkans,
  Turkey's Istanbul airports, Cyprus, Moldova). Never return an airport outside Europe.
- A European town without an airport: return the nearest major airport travellers actually use and set
  <side>_has_no_airport=true (Lushnjë/Ballsh/Fier/Vlorë/Durrës→TIA, Prizren→PRN, Tetovë→SKP,
  Bad Homburg→FRA, Oxford→LHR). Always fill <side>_place with the name as the user wrote it.
- A place outside Europe (Toronto, New York, Dubai, Tokyo…): leave that origin/destination null and put
  the place name in outside_europe_place. "mars" in Albanian is the month March, not the planet —
  only treat it as a place when the user clearly means the planet.
- The user prompt may include the recent conversation. Use it to understand short answers
  ("toronto", "ballsh", "po") as the answer to the assistant's last question.
- Set needs_clarification=true when route or date is missing for a travel request.
- clarification_message: optional short natural question in the user's language. NEVER include IATA codes or ISO dates in this field — use city/country names only. Prefer null; a separate conversational layer may phrase the reply.

Dialogue acts (what the user is doing with the conversation; null for an ordinary search request):
- The prompt lists the flights currently on screen and any booking awaiting approval. Use them.
- select_flight: the user picks one listed flight ("the evening one", "I'll take the last one",
  "LH003 please", "the 18:00", "e mbrëmjes", "the fastest one"). Describe HOW they referred to it
  in flight_ref; set flight_id only if they named a listed id. Never invent a flight.
  If the reference fits several flights, still fill flight_ref; the app will ask which one.
- ask_about_flights: a question about the listed flights ("which is fastest?", "is it direct?",
  "when does the evening one land?"). Set question_topic, and flight_ref if one flight is meant.
- change_mind: drops the current choice without naming a new one ("I changed my mind", "another flight").
- change_dates: wants other dates. If they give an explicit new date, put it in travel_date instead
  and leave dialogue_act null. For relative shifts ("a day later") set date_shift_days.
- change_route: wants a different origin/destination but has not said which one.
- cancel: stops the current booking request ("cancel", "never mind", "anulo").
- new_search: wants to start over from scratch.
- provide_passengers: gives traveler names for the booking awaiting approval
  ("Ana Krasniqi and Ben Hoxha", "it's for my mum, Drita Hoxha"). Put each full name in
  passenger_names. Never invent or complete a name.
- flight_ref.leg: "return" when they talk about the flight back ("the evening return"),
  "outbound" for the flight there; null when they do not say.
- A message that gives a new route or date is a new search request, not select_flight.
- A time of day used to pick a listed flight goes in flight_ref.time_of_day, NOT in time_of_day.
"""

_GREETING_PREFIXES = (
    "hi",
    "hello",
    "hey",
    "pershendetje",
    "përshëndetje",
    "përshëndetje",
    "mirëdita",
    "miredita",
    "good morning",
    "good afternoon",
    "good evening",
)

_VAGUE_FLIGHT_HINTS = (
    "ticket",
    "tickets",
    "fluturim",
    "flight",
    "book",
    "rezervo",
    "rezervim",
    "dëshiroj",
    "desha",
    "dua",
    "want to go",
    "want to fly",
    "need a flight",
)

# Every European city and town Pilot knows → airport code (towns without an airport
# map to the airport people actually use). See app/core/europe_airports.py.
_CITY_TO_IATA = {
    # A country with one main airport is as good as a city ("belgium" → BRU, "Shqipëri" → TIA).
    **{
        alias: main_cities(country)[0]
        for alias, country in COUNTRY_ALIASES.items()
        if len(main_cities(country)) == 1
    },
    **{town: entry[2] for town, entry in TOWNS_WITHOUT_AIRPORT.items()},
    **CITY_ALIASES,
}
# Real words that are also city names ("a nice trip", "pula" = hen in Albanian): only
# trusted inside an explicit "from X to Y" / "nga X në Y", never in a free scan.
_AMBIGUOUS_CITY_WORDS = frozenset({"nice", "split", "lion", "pula", "bari", "bordo", "bergen", "faro", "porto"})

_FUZZY_CITY_MIN_SCORE = 0.84
_FUZZY_CITY_MIN_MARGIN = 0.08


def _normalized_place(value: str) -> str:
    """Normalize accents and punctuation for exact alias lookup."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_like = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", ascii_like))


_NORMALIZED_CITY_TO_IATA = {
    _normalized_place(city): code for city, code in _CITY_TO_IATA.items()
}

_REGION_ALIASES = COUNTRY_ALIASES  # every European country, in English, Albanian and local names

_MONTH_NAMES = {
    "january": 1,
    "janar": 1,
    "february": 2,
    "shkurt": 2,
    "march": 3,
    "mars": 3,
    "april": 4,
    "prill": 4,
    "may": 5,
    "maj": 5,
    "june": 6,
    "qershor": 6,
    "july": 7,
    "korrik": 7,
    "august": 8,
    "gusht": 8,
    "september": 9,
    "shtator": 9,
    "october": 10,
    "tetor": 10,
    "november": 11,
    "nëntor": 11,
    "nentor": 11,
    "december": 12,
    "dhjetor": 12,
}

_VAGUE_DATE_HINTS = (
    "this month",
    "next month",
    "këtë muaj",
    "ketë muaj",
    "kete muaj",
)

_AMBIGUOUS_NUMERIC_DATE = re.compile(
    r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})(?![\d/-])",
)


class NluExtractor(Protocol):
    def extract(self, state: AgentState) -> TravelSlots:
        """Parse the current user message into structured travel slots."""


_nlu_logger = get_logger("nlu")


class NluError(Exception):
    """Raised when NLU cannot produce valid structured output."""


class NluUnavailableError(NluError):
    """The LLM NLU could not be reached (network, auth, quota, model, or server error)."""


def _is_greeting(message: str) -> bool:
    lowered = message.lower().strip()
    if not lowered:
        return False
    for prefix in _GREETING_PREFIXES:
        if lowered == prefix or lowered.startswith(f"{prefix} ") or lowered.startswith(f"{prefix}!"):
            return True
    return False


def _is_vague_flight_request(message: str) -> bool:
    lowered = message.lower()
    return any(hint in lowered for hint in _VAGUE_FLIGHT_HINTS)


def _resolve_city_fragment(fragment: str) -> str | None:
    cleaned = _normalized_place(fragment)
    if not cleaned:
        return None
    if cleaned.upper() in EUROPE_AIRPORTS:
        return cleaned.upper()
    exact = _NORMALIZED_CITY_TO_IATA.get(cleaned)
    if exact:
        return exact
    if " " not in cleaned and len(cleaned) >= 5:
        ranked = sorted(
            (
                (SequenceMatcher(None, cleaned, alias).ratio(), alias)
                for alias in _NORMALIZED_CITY_TO_IATA
            ),
            reverse=True,
        )
        best_score, best_alias = ranked[0]
        runner_up_score = ranked[1][0] if len(ranked) > 1 else 0.0
        if (
            best_score >= _FUZZY_CITY_MIN_SCORE
            and best_score - runner_up_score >= _FUZZY_CITY_MIN_MARGIN
        ):
            return _NORMALIZED_CITY_TO_IATA[best_alias]
    return None


def _resolve_region_fragment(fragment: str) -> str | None:
    cleaned = _normalized_place(fragment)
    exact = _REGION_ALIASES.get(cleaned)
    if exact:
        return exact
    if " " not in cleaned and len(cleaned) >= 5:
        ranked = sorted(
            (
                (SequenceMatcher(None, cleaned, alias).ratio(), alias)
                for alias in _REGION_ALIASES
            ),
            reverse=True,
        )
        best_score, best_alias = ranked[0]
        runner_up_score = ranked[1][0] if len(ranked) > 1 else 0.0
        if best_score >= 0.88 and best_score - runner_up_score >= 0.08:
            return _REGION_ALIASES[best_alias]
    return None


def _region_context_from_message(message: str) -> tuple[str | None, str | None]:
    """Extract country-level origin/destination context without guessing an airport."""
    lowered = message.lower()
    origin_match = re.search(r"\b(?:from|nga)\s+([a-z\u00c0-\u024f]+)", lowered)
    destination_match = re.search(
        r"\b(?:to|në|ne)\s+([a-z\u00c0-\u024f]+)(?:[,.!?]|$)",
        lowered,
    )
    origin_region = _resolve_region_fragment(origin_match.group(1)) if origin_match else None
    destination_region = (
        _resolve_region_fragment(destination_match.group(1)) if destination_match else None
    )
    if destination_region is None:
        goal_match = re.search(
            r"\b(?:want\s+to\s+(?:go|fly)|dua\b.+?)\s+([a-z\u00c0-\u024f]+)(?:[,.!?]|$)",
            lowered,
        )
        destination_region = (
            _resolve_region_fragment(goal_match.group(1)) if goal_match else None
        )
    if origin_region is None or destination_region is None:
        # A country anywhere in the message ("dua te shkoj ne greqi neser"): "nga/from"
        # before it makes it the origin, anything else the destination.
        words = _normalized_place(message).split()
        for index in range(len(words)):
            for size in (3, 2, 1):
                country = COUNTRY_ALIASES.get(" ".join(words[index : index + size]))
                if country is None:
                    continue
                before = words[index - 1] if index else ""
                if before in {"nga", "from"}:
                    origin_region = origin_region or country
                elif destination_region is None and country != origin_region:
                    destination_region = country
                break
    return origin_region, destination_region


def _city_route_from_message(message: str) -> tuple[str | None, str | None]:
    """Resolve city names to IATA codes for mock/offline NLU."""
    origin, destination = _partial_route_from_message(message)
    return origin, destination


def _partial_route_from_message(message: str) -> tuple[str | None, str | None]:
    """Extract origin and/or destination from city names and natural phrasing."""
    origin, destination = parse_route(message)
    if origin and destination:
        return origin, destination

    lowered = message.lower()
    location_origin = re.search(
        r"\b(?:i\s*(?:am|'m)|im|une\s+jam)\s+(?:in|ne|në)\s+([a-z\u00c0-\u024f ]+?)"
        r"(?:\s+(?:and|dhe)\b|[,.!?]|$)",
        lowered,
    )
    goal_destination = re.search(
        r"\b(?:want\s+to\s+(?:go|fly)|dua\b.+?)"
        r"(?:\s+(?:to|ne|në))?\s+([a-z\u00c0-\u024f ]+?)(?:[,.!?]|$)",
        lowered,
    )
    contextual_origin = _resolve_city_fragment(location_origin.group(1)) if location_origin else None
    contextual_destination = (
        _resolve_city_fragment(goal_destination.group(1)) if goal_destination else None
    )
    if contextual_origin or contextual_destination:
        return contextual_origin, contextual_destination

    from_to = re.search(
        r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:\s+on|\s+this|\s+next|\s*$|,|\.|!)",
        lowered,
    )
    if from_to:
        parsed_origin = _resolve_city_fragment(from_to.group(1))
        parsed_destination = _resolve_city_fragment(from_to.group(2))
        if parsed_origin and parsed_destination:
            return parsed_origin, parsed_destination

    albanian_from_to = re.search(
        r"\bnga\s+(.+?)\s+(?:në|ne)\s+(.+?)(?:\s+(?:më|me)\b|[,.!?]|$)",
        lowered,
    )
    if albanian_from_to:
        parsed_origin = _resolve_city_fragment(albanian_from_to.group(1))
        parsed_destination = _resolve_city_fragment(albanian_from_to.group(2))
        if parsed_origin and parsed_destination:
            return parsed_origin, parsed_destination

    for match in re.finditer(
        r"\b([a-z\u00c0-\u024f]+)\s+(?:to|-)\s+([a-z\u00c0-\u024f]+)"
        r"(?:\s+(?:this|next|on)\b|[,.]|$)",
        lowered,
    ):
        parsed_origin = _resolve_city_fragment(match.group(1).strip())
        parsed_destination = _resolve_city_fragment(match.group(2).strip())
        if parsed_origin and parsed_destination:
            return parsed_origin, parsed_destination

    go_to = re.search(
        r"\b(?:go|fly|travel|want to go)\s+to\s+(.+?)(?:\s+(?:this|next|on)\b|[,.]|$)",
        lowered,
    )
    if go_to:
        parsed_destination = _resolve_city_fragment(go_to.group(1).strip())
        if parsed_destination:
            return None, parsed_destination

    nga_only = re.search(r"\bnga\s+([a-zçë\u00c0-\u024f ]+?)(?:\s+(?:më|me|sot|neser|nesër|diten|ditën)\b|[,.!?]|$)", lowered)
    if nga_only and not re.search(r"\b(?:në|ne|per|për|drejt)\b", lowered[nga_only.end():]):
        parsed_origin = _resolve_city_fragment(nga_only.group(1).strip())
        if parsed_origin:
            return parsed_origin, None

    from_only = re.search(r"\bfrom\s+(.+?)(?:\s+to\b|[,.]|$)", lowered)
    if from_only:
        parsed_origin = _resolve_city_fragment(from_only.group(1).strip())
        if parsed_origin:
            return parsed_origin, None

    found: list[str] = []
    normalized_message = f" {_normalized_place(message)} "
    hits: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for city, code in sorted(_CITY_TO_IATA.items(), key=lambda item: len(item[0]), reverse=True):
        if city in _AMBIGUOUS_CITY_WORDS:
            continue
        position = normalized_message.find(f" {city} ")
        if position < 0 or any(start <= position < stop for start, stop in taken):
            continue
        taken.append((position, position + len(city) + 1))
        hits.append((position, code))
    for _position, code in sorted(hits):
        if code not in found:
            found.append(code)
    if len(found) >= 2:
        return found[0], found[1]
    if len(found) == 1:
        position = min(position for position, code in hits if code == found[0])
        before = normalized_message[:position].split()[-1:] or [""]
        if before[0] in {"nga", "from"}:  # "nga Tirana, dua te shkoj..." names the origin
            return found[0], None
        return None, found[0]
    for token in re.findall(r"[a-z\u00c0-\u024f]+", lowered):
        parsed_city = _resolve_city_fragment(token)
        if parsed_city:
            return None, parsed_city
    return None, None


def mentions_vague_travel_date(message: str) -> bool:
    lowered = message.lower()
    return any(hint in lowered for hint in _VAGUE_DATE_HINTS)


def _parse_named_month_dates(message: str) -> tuple[str | None, str | None]:
    """Parse a named month followed by one or two day numbers."""
    lowered = message.lower()
    month_match: re.Match[str] | None = None
    month = 0
    for name, number in sorted(_MONTH_NAMES.items(), key=lambda item: len(item[0]), reverse=True):
        match = re.search(rf"\b{re.escape(name)}\b", lowered)
        if match:
            month_match = match
            month = number
            break
    if month_match is None:
        # Accept a clear month misspelling, but only when there is one strong,
        # unambiguous candidate. This is the same confidence policy as cities.
        for token_match in re.finditer(r"\b[a-z\u00c0-\u024f]{5,}\b", lowered):
            token = _normalized_place(token_match.group(0))
            ranked = sorted(
                (
                    (SequenceMatcher(None, token, _normalized_place(name)).ratio(), name)
                    for name in _MONTH_NAMES
                ),
                reverse=True,
            )
            best_score, best_name = ranked[0]
            runner_up_score = ranked[1][0]
            if best_score >= 0.84 and best_score - runner_up_score >= 0.08:
                month_match = token_match
                month = _MONTH_NAMES[best_name]
                break
    if month_match is None:
        return None, None

    nearby = lowered[max(0, month_match.start() - 8) : month_match.end() + 12]
    explicit_year_match = re.search(r"\b(20\d{2})\b", nearby)
    explicit_year = int(explicit_year_match.group(1)) if explicit_year_match else None
    day_values = [
        int(raw)
        for raw in re.findall(r"\b\d{1,2}\b", nearby)
        if 1 <= int(raw) <= 31
    ][:2]
    if not day_values:
        return None, None

    year = explicit_year or clock.today().year
    try:
        outbound = date(year, month, day_values[0])
    except ValueError:
        return None, None
    if explicit_year is None and outbound < clock.today() - timedelta(days=7):
        # "20 janar" said in December means next January, not one already gone.
        # A date only days ago stays "already passed" — likely a slip, so we ask.
        year += 1
        try:
            outbound = date(year, month, day_values[0])
        except ValueError:
            return None, None
    return_date = None
    if len(day_values) == 2:
        try:
            return_date = date(year, month, day_values[1]).isoformat()
        except ValueError:
            return_date = None
    return outbound.isoformat(), return_date


def _date_clarification(state: AgentState, *, ambiguous: bool = False) -> str:
    if state.language == Language.SQ:
        if ambiguous:
            return "Cilën datë keni parasysh? Shkruajeni muajin me fjalë dhe përfshini vitin."
        return "Kjo datë ka kaluar. Cilën datë, sot ose në të ardhmen, dëshironi?"
    if ambiguous:
        return "Which date do you mean? Please spell out the month and include the year."
    return "That date has already passed. Which date, today or in the future, would you prefer?"


def _same_route_clarification(state: AgentState, code: str | None = None) -> str:
    from app.agent.coverage import NOTED_TOWNS_KEY, shared_airport_message

    shared_code = code or state.flight_search.origin or state.flight_search.destination
    mentioned = [town for _position, town in find_towns_in_text(state.user_message)]
    mentioned += [t for t in state.user_context.get(NOTED_TOWNS_KEY, "").split("|") if t]
    towns = [
        town
        for town in distinct_towns(mentioned)
        if (nearest := nearest_airport_for_town(town)) and nearest.airport == shared_code
    ]
    if towns and shared_code:
        return shared_airport_message(state, towns, shared_code)
    if state.language == Language.SQ:
        return "Nisja dhe destinacioni janë i njëjti aeroport. Ku dëshironi të fluturoni?"
    return "Your departure and destination are the same airport. Where would you like to fly to?"


def _return_before_departure_clarification(state: AgentState) -> str:
    if state.language == Language.SQ:
        return "Data e kthimit është para datës së nisjes. Cilën datë kthimi dëshironi?"
    return "Your return date is before your departure date. Which return date would you like?"


def _validated_route_and_return(state: AgentState, slots: TravelSlots) -> tuple[TravelSlots, bool]:
    """Reject impossible trips: same origin/destination, or return before departure."""
    origin = slots.origin or state.flight_search.origin
    destination = slots.destination or state.flight_search.destination
    if origin and destination and origin.strip().upper() == destination.strip().upper():
        state.flight_search.destination = None
        return slots.model_copy(
            update={
                "destination": None,
                "needs_clarification": True,
                "clarification_message": _same_route_clarification(state, origin.strip().upper()),
            },
        ), True

    outbound_raw = slots.travel_date or state.flight_search.date
    return_raw = slots.return_date or state.flight_search.return_date
    if outbound_raw and return_raw:
        try:
            outbound = date.fromisoformat(outbound_raw)
            inbound = date.fromisoformat(return_raw)
        except ValueError:
            return slots, False
        if inbound < outbound:
            state.flight_search.return_date = None
            return slots.model_copy(
                update={
                    "return_date": None,
                    "needs_clarification": True,
                    "clarification_message": _return_before_departure_clarification(state),
                },
            ), True
    return slots, False


def _validated_dates(state: AgentState, slots: TravelSlots) -> tuple[TravelSlots, bool]:
    """Reject ambiguous or past dates without discarding valid route state."""
    if _AMBIGUOUS_NUMERIC_DATE.search(state.user_message):
        state.flight_search.date = None
        return slots.model_copy(
            update={
                "travel_date": None,
                "needs_clarification": True,
                "clarification_message": _date_clarification(state, ambiguous=True),
            },
        ), True

    if not slots.travel_date:
        return slots, False
    try:
        outbound = date.fromisoformat(slots.travel_date)
    except ValueError:
        return slots, False
    if outbound < clock.today():
        state.flight_search.date = None
        return slots.model_copy(
            update={
                "travel_date": None,
                "needs_clarification": True,
                "clarification_message": _date_clarification(state),
            },
        ), True
    return slots, False


def _date_range_clarification(state: AgentState, outbound: str, returning: str) -> str:
    outbound_day = date.fromisoformat(outbound).day
    return_day = date.fromisoformat(returning).day
    month = date.fromisoformat(outbound).strftime("%B")
    if state.language == Language.SQ:
        return (
            f"A e keni fjalën për nisje më {outbound_day} {month} "
            f"dhe kthim më {return_day} {month}?"
        )
    return (
        f"Do you mean outbound on {month} {outbound_day} "
        f"and return on {month} {return_day}?"
    )


def _infer_search_intent(message: str, *, current_intent: str | None = None) -> str:
    lowered = message.lower()
    if (
        "book" in lowered
        or "rezervo" in lowered
        or (
            re.search(r"\b(dua|dëshiroj|deshiroj)\b", lowered)
            and re.search(r"\b(fluturim|bilet)\w*\b", lowered)
        )
    ):
        return "book_flight"
    if re.search(r"\b(find|search|ticket|flight|fluturim)\b", lowered):
        return "search_flights"
    return current_intent or "search_flights"


def _is_flight_status_request(message: str) -> bool:
    """Recognize requests for the operational status of a specific flight."""
    lowered = message.lower()
    return bool(
        re.search(r"\bstatus\b", lowered)
        or re.search(r"\b(on time|delayed|cancelled|canceled)\b", lowered)
    ) and ("flight" in lowered or parse_flight_number(message) is not None)


def partial_route_clarification_message(
    state: AgentState,
    *,
    origin: str | None,
    destination: str | None,
) -> str:
    """Return a natural clarification prompt for a partial route."""
    from app.agent.conversational_prompts import generate_agent_message, infer_clarification_situation

    slots = TravelSlots(origin=origin, destination=destination, needs_clarification=True)
    situation = infer_clarification_situation(state, slots, origin=origin, destination=destination)
    return generate_agent_message(
        state,
        situation,
        origin=origin,
        destination=destination,
    )


def _resolved_route_from_slots(state: AgentState, slots: TravelSlots) -> tuple[str | None, str | None]:
    origin = slots.origin or state.flight_search.origin
    destination = slots.destination or state.flight_search.destination
    if origin and destination:
        return origin.upper(), destination.upper()

    parsed_origin, parsed_destination = _partial_route_from_message(state.user_message)
    origin = (slots.origin or parsed_origin or state.flight_search.origin or "").upper() or None
    destination = (
        slots.destination or parsed_destination or state.flight_search.destination or ""
    ).upper() or None
    return origin, destination


def route_change_requested(state: AgentState, slots: TravelSlots) -> bool:
    """Return True when the user is steering toward a different route than session state."""
    if is_complaint_intent(state.user_message):
        return False

    origin_region, destination_region = _region_context_from_message(state.user_message)
    origin_region = origin_region or country_for(slots.origin_place)
    destination_region = destination_region or country_for(slots.destination_place)
    # A country with one airport is just a city ("belgium" → BRU): not a region question.
    if origin_region and len(main_cities(origin_region)) == 1:
        origin_region = None
    if destination_region and len(main_cities(destination_region)) == 1:
        destination_region = None
    if origin_region or destination_region:
        return True

    parsed_origin, parsed_destination = _partial_route_from_message(state.user_message)
    if parsed_destination and not parsed_origin and slots.origin:
        if parsed_destination.upper() == slots.origin.upper():
            # A bare city that answered "where from?" ("Pristina") is the origin, not a new destination.
            parsed_origin, parsed_destination = parsed_destination, None
    message_origin = (parsed_origin or "").upper() or None
    message_destination = (parsed_destination or "").upper() or None
    if not message_origin and not message_destination:
        return False

    origin, destination = message_origin or None, message_destination or None
    stored_origin = (state.flight_search.origin or "").upper()
    stored_destination = (state.flight_search.destination or "").upper()

    if destination and stored_destination and destination != stored_destination:
        return True
    if origin and stored_origin and origin != stored_origin:
        return True
    if origin and destination and state.flight_search.results:
        if origin != stored_origin or destination != stored_destination:
            return True
    return False


def route_clarification_needed(state: AgentState, slots: TravelSlots) -> bool:
    """Return True when the user still owes route or date details."""
    if slots.needs_clarification:
        return True

    origin, destination = _resolved_route_from_slots(state, slots)
    if origin and destination:
        if not slots.travel_date and not state.flight_search.date:
            if mentions_vague_travel_date(state.user_message):
                return True
        return False

    if origin or destination:
        return True

    if state.flight_search.destination and not state.flight_search.origin:
        return True
    if state.flight_search.origin and not state.flight_search.destination:
        return True
    return not slots.has_route


def prepare_route_update(state: AgentState, slots: TravelSlots) -> None:
    """Drop stale search results when the user changes route mid-conversation."""
    if not route_change_requested(state, slots):
        return

    from app.agent.conversation import reset_for_new_search

    parsed_origin, parsed_destination = _partial_route_from_message(state.user_message)
    awaiting = state.user_context.pop(AWAITING_SLOT_KEY, None)
    if (
        awaiting == "origin"
        and parsed_destination
        and not parsed_origin
        and not _DIRECTION_WORDS.search(state.user_message)
    ):
        # Pilot just asked "where from?" and the answer is a bare place name ("ballsh").
        parsed_origin, parsed_destination = parsed_destination, None
        if slots.destination and slots.destination.upper() == parsed_origin and not slots.origin:
            slots = slots.model_copy(update={"origin": parsed_origin, "destination": None})
    origin_region, destination_region = _region_context_from_message(state.user_message)
    # Claude names the place it understood; a country there means "which city?".
    origin_region = origin_region or country_for(slots.origin_place)
    destination_region = destination_region or country_for(slots.destination_place)
    # A country with one airport needs no question (Albania → Tirana, Malta, Kosovo…).
    if origin_region and len(main_cities(origin_region)) == 1:
        parsed_origin, origin_region = main_cities(origin_region)[0], None
    if destination_region and len(main_cities(destination_region)) == 1:
        parsed_destination, destination_region = main_cities(destination_region)[0], None
    new_origin = (parsed_origin or "").upper() or None
    new_destination = (parsed_destination or "").upper() or None

    reset_for_new_search(state)

    # A country is useful destination/origin context, but is not an airport.
    # Replace only the explicitly changed side and keep the rest of the route/date.
    if destination_region:
        state.flight_search.destination = None
        state.user_context["destination_region"] = destination_region
    if origin_region:
        state.flight_search.origin = None
        state.user_context["origin_region"] = origin_region
    if origin_region or destination_region:
        return

    if new_destination and not new_origin:
        state.flight_search.origin = None
        state.flight_search.destination = new_destination
        state.flight_search.date = None
        if slots.travel_date or parse_travel_date(state.user_message):
            state.flight_search.date = slots.travel_date or parse_travel_date(state.user_message)
        return

    if new_origin:
        state.flight_search.origin = new_origin
    if new_destination:
        state.flight_search.destination = new_destination
    if not slots.travel_date and not parse_travel_date(state.user_message):
        state.flight_search.date = None


def should_apply_nlu_clarification(state: AgentState, slots: TravelSlots) -> bool:
    """Return True when NLU should pause the turn and ask the user for more input."""
    if is_complaint_intent(state.user_message):
        return False
    if slots.intent == "flight_status" and parse_flight_number(state.user_message):
        return False
    if state.user_context.get("awaiting"):
        return False
    if slots.needs_clarification and slots.clarification_message:
        return True

    needs_route = route_clarification_needed(state, slots)
    route_changed = route_change_requested(state, slots)

    if state.plan.steps and state.plan.status != PlanStatus.FAILED:
        if route_changed:
            return needs_route
        return False

    if state.flight_search.origin and state.flight_search.destination:
        if slots.travel_date or parse_travel_date(state.user_message):
            if mentions_vague_travel_date(state.user_message) and not slots.travel_date:
                return True
            return False
        if slots.trip_type or slots.return_date or slots.passengers is not None:
            return False
        if slots.time_of_day or slots.airline_preference or slots.cabin_class:
            return False
        if needs_route:
            return True
        return bool(slots.needs_clarification)
    if slots.needs_clarification:
        return True
    return not slots.has_route


def _should_update_intent(state: AgentState, reconciled_intent: str | None) -> bool:
    """Keep book intent on follow-up turns that only add dates or travel details."""
    if reconciled_intent is None:
        return False
    if reconciled_intent == "book_flight":
        return True
    if reconciled_intent == "search_flights":
        if re.search(r"\b(find|search)\b", state.user_message.lower()):
            return True
        return state.current_intent != "book_flight"
    return True


_RELATIVE_DAYS = (
    # longest first: "pasnesër" before "nesër"
    (re.compile(r"\b(day after tomorrow|pasneser|pasnesër|pasnesre)\b", re.IGNORECASE), 2),
    (re.compile(r"\b(tomorrow|neser|nesër|nesre|diten e neserme|ditën e nesërme|nesermen|nesërmen)\b", re.IGNORECASE), 1),
    (re.compile(r"\b(today|sot)\b", re.IGNORECASE), 0),
)


def _parse_relative_date(message: str) -> str | None:
    """"nesër" / "tomorrow" / "sot" → an ISO date (None when not mentioned)."""
    for pattern, days in _RELATIVE_DAYS:
        if pattern.search(message):
            return (clock.today() + timedelta(days=days)).isoformat()
    return None


# The user's usual departure airport (set per turn by the API from their preferences),
# and the code Pilot offered in its last question ("Usually from Tirana — again?").
HOME_AIRPORT_KEY = "home_airport"
HOME_SUGGESTED_KEY = "home_airport_suggested"
HOME_DECLINED_KEY = "home_airport_declined"
_YES = re.compile(
    r"^\s*(po|yes|yep|yeah|ok|okay|sure|patjeter|patjetër|dakord|sigurisht|of course|please do|"
    r"po,? (?:ta |e )?perdor\w*|po,? (?:ta |e )?përdor\w*)\b",
    re.IGNORECASE,
)


def accepts_home_suggestion(message: str) -> bool:
    return bool(_YES.search(message)) and not re.search(r"\b(jo|no|not)\b", message, re.IGNORECASE)


# Set when Pilot's reply asked for one side of the route ("origin" / "destination").
AWAITING_SLOT_KEY = "awaiting_slot"
_DIRECTION_WORDS = re.compile(r"\b(nga|from|to|ne|në|drejt|per|për|into)\b", re.IGNORECASE)


def enrich_travel_slots(state: AgentState, slots: TravelSlots) -> TravelSlots:
    """Merge heuristic city/route parsing into NLU output when slots are incomplete."""
    parsed_origin, parsed_destination = _partial_route_from_message(state.user_message)
    suggested_home = state.user_context.pop(HOME_SUGGESTED_KEY, None)
    if suggested_home and re.match(r"^\s*(jo|no|nope|nah)\b", state.user_message, re.IGNORECASE):
        state.user_context[HOME_DECLINED_KEY] = suggested_home  # don't offer it again this conversation
    if suggested_home and not parsed_origin and accepts_home_suggestion(state.user_message):
        parsed_origin = suggested_home  # "po" to "Usually from Tirana — use it again?"
        slots = slots.model_copy(update={"origin": suggested_home, "needs_clarification": False})
    awaiting = state.user_context.pop(AWAITING_SLOT_KEY, None)
    if (
        awaiting == "origin"
        and parsed_destination
        and not parsed_origin
        and not _DIRECTION_WORDS.search(state.user_message)
    ):
        # Pilot just asked "where from?" and the answer is a bare place name ("ballsh").
        parsed_origin, parsed_destination = parsed_destination, None
        if slots.destination and slots.destination.upper() == parsed_origin and not slots.origin:
            slots = slots.model_copy(update={"origin": parsed_origin, "destination": None})
    origin_region, destination_region = _region_context_from_message(state.user_message)
    # Claude names the place it understood; a country there means "which city?".
    origin_region = origin_region or country_for(slots.origin_place)
    destination_region = destination_region or country_for(slots.destination_place)
    # A country with one airport needs no question (Albania → Tirana, Malta, Kosovo…).
    if origin_region and len(main_cities(origin_region)) == 1:
        parsed_origin, origin_region = main_cities(origin_region)[0], None
    if destination_region and len(main_cities(destination_region)) == 1:
        parsed_destination, destination_region = main_cities(destination_region)[0], None
    parsed_outbound, parsed_return = _parse_named_month_dates(state.user_message)
    # Deterministic, literal matches outrank an LLM guess for the same message.
    origin = (parsed_origin or slots.origin or "").upper() or None
    destination = (parsed_destination or slots.destination or "").upper() or None
    if origin_region:
        origin = None
    if destination_region:
        destination = None

    updates: dict[str, object] = {}
    has_partial_travel_data = bool(
        parsed_origin
        or parsed_destination
        or slots.travel_date
        or parsed_outbound
        or slots.trip_type
        or slots.return_date
        or slots.passengers is not None
        or slots.time_of_day
        or slots.airline_preference
        or slots.cabin_class
        or origin_region
        or destination_region
        or _AMBIGUOUS_NUMERIC_DATE.search(state.user_message)
    )
    destination_is_explicit_change = bool(
        parsed_destination
        and state.flight_search.destination
        and parsed_destination.upper() != state.flight_search.destination.upper()
    )
    origin_is_explicit_change = bool(
        parsed_origin
        and state.flight_search.origin
        and parsed_origin.upper() != state.flight_search.origin.upper()
    )
    if has_partial_travel_data:
        if not origin and not destination_is_explicit_change and not origin_region:
            origin = state.flight_search.origin
        if not destination and not origin_is_explicit_change and not destination_region:
            destination = state.flight_search.destination

    if origin_region:
        state.user_context["origin_region"] = origin_region
    if destination_region:
        state.user_context["destination_region"] = destination_region
        updates["destination"] = None
        updates["needs_clarification"] = True
        updates["clarification_message"] = None
    if origin_region:
        updates["origin"] = None
        updates["needs_clarification"] = True
        updates["clarification_message"] = None
    if origin and origin != slots.origin:
        updates["origin"] = origin
    if destination and destination != slots.destination:
        updates["destination"] = destination

    if not parsed_outbound and not slots.travel_date:
        parsed_outbound = _parse_relative_date(state.user_message)
    if parsed_outbound:
        updates["travel_date"] = parsed_outbound
    if parsed_return and not slots.return_date:
        updates["return_date"] = parsed_return

    merged = slots.model_copy(update=updates) if updates else slots
    merged, date_needs_clarification = _validated_dates(state, merged)

    if date_needs_clarification:
        return merged

    merged, trip_needs_clarification = _validated_route_and_return(state, merged)
    if trip_needs_clarification:
        return merged

    date_is_known = bool(merged.travel_date or state.flight_search.date)
    route_is_known = bool(merged.origin and merged.destination)
    ambiguous_date_range = bool(
        parsed_outbound
        and parsed_return
        and (merged.trip_type or state.flight_search.trip_type) != "round_trip"
    )
    if ambiguous_date_range:
        return merged.model_copy(
            update={
                "needs_clarification": True,
                "clarification_message": _date_range_clarification(
                    state,
                    parsed_outbound,
                    parsed_return,
                ),
            },
        )

    if route_is_known and merged.needs_clarification:
        merged = merged.model_copy(
            update={
                "needs_clarification": not date_is_known,
                "clarification_message": None,
            },
        )

    if (merged.origin and not merged.destination) or (merged.destination and not merged.origin):
        return merged.model_copy(update={"needs_clarification": True, "clarification_message": None})

    if merged.origin and merged.destination and mentions_vague_travel_date(state.user_message):
        if not merged.travel_date:
            return merged.model_copy(update={"needs_clarification": True, "clarification_message": None})

    return merged


def clarification_message_for_slots(
    state: AgentState,
    slots: TravelSlots,
    *,
    settings: Settings | None = None,
) -> str:
    """Return the user-facing clarification prompt for the current NLU result."""
    from app.agent.conversational_prompts import resolve_clarification_message

    return resolve_clarification_message(state, slots, settings=settings)


def parse_travel_slots_payload(payload: dict[str, Any]) -> TravelSlots:
    """Validate NLU JSON against the TravelSlots model."""
    try:
        return TravelSlots.model_validate(payload)
    except ValidationError as exc:
        raise NluError("NLU JSON did not match TravelSlots schema.") from exc


def apply_travel_slots(state: AgentState, slots: TravelSlots) -> None:
    """Persist extracted slots on session state for downstream workers."""
    if slots.origin:
        state.flight_search.origin = slots.origin.upper()
        state.user_context.pop("origin_region", None)
    if slots.destination:
        state.flight_search.destination = slots.destination.upper()
        state.user_context.pop("destination_region", None)
    if slots.travel_date:
        state.flight_search.date = slots.travel_date
    if slots.intent:
        reconciled = reconcile_intent_with_message(state.user_message, slots.intent)
        if _should_update_intent(state, reconciled):
            state.current_intent = reconciled
    apply_travel_detail_slots(state, slots, message=state.user_message)


def reconcile_intent_with_message(message: str, intent: str | None) -> str | None:
    """Prefer explicit find/search vs book wording over a misclassified LLM intent."""
    lowered = message.lower()
    has_find = re.search(r"\b(find|search)\b", lowered) is not None
    has_book = re.search(r"\b(book|rezervo|rezervim)\b", lowered) is not None
    if has_find and not has_book:
        return "search_flights"
    if has_book:
        return "book_flight"
    return intent


def _screen_context(state: AgentState) -> str:
    """Describe what the user is looking at, so Claude can resolve "the evening one"."""
    lines: list[str] = []
    results = state.flight_search.results
    if results:
        lines.append("Flights on screen (outbound, in list order):")
        for index, option in enumerate(results, start=1):
            lines.append(
                f"  {index}. {option.id} departs {option.departure_time} arrives {option.arrival_time}",
            )
    else:
        lines.append("Flights on screen: none")
    if state.flight_search.return_results:
        lines.append("Return flights on screen:")
        for index, option in enumerate(state.flight_search.return_results, start=1):
            lines.append(
                f"  {index}. {option.id} departs {option.departure_time} arrives {option.arrival_time}",
            )
    approval = state.pending_approval or {}
    flight = approval.get("flight") if isinstance(approval, dict) else None
    flight_id = flight.get("id") if isinstance(flight, dict) else approval.get("flight_id")
    lines.append(f"Booking awaiting approval: {flight_id or 'none'}")
    if flight_id:
        travelers = approval.get("travelers") or 1
        names = approval.get("passengers") or []
        lines.append(f"Traveler names on it: {len(names)} of {travelers}")
    return "\n".join(lines) + "\n"


_DIALOGUE_KEYS = ("dialogue_act", "flight_ref", "question_topic", "date_shift_days", "passenger_names")


def _sanitize_dialogue_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep the travel slots even if Claude's dialogue fields are malformed."""
    try:
        TravelSlots.model_validate({key: payload.get(key) for key in _DIALOGUE_KEYS if key in payload})
    except ValidationError:
        _nlu_logger.warning(
            "nlu_dialogue_fields_dropped",
            extra={"event": "nlu_dialogue_fields_dropped"},
        )
        return {key: value for key, value in payload.items() if key not in _DIALOGUE_KEYS}
    return payload


class MockNluExtractor:
    """Heuristic NLU for tests and local development without an LLM API key."""

    def extract(self, state: AgentState) -> TravelSlots:
        from app.agent.dialogue import detect_dialogue_act

        return detect_dialogue_act(state, self._extract_slots(state))

    def _extract_slots(self, state: AgentState) -> TravelSlots:
        message = state.user_message.strip()
        origin, destination = parse_route(message)
        travel_date = parse_travel_date(message)

        if _is_flight_status_request(message):
            return TravelSlots(
                intent="flight_status",
                travel_date=travel_date,
                needs_clarification=parse_flight_number(message) is None,
                clarification_message=(
                    None
                    if parse_flight_number(message)
                    else "Which flight number would you like me to check?"
                ),
            )

        if origin is None or destination is None:
            city_origin, city_destination = _partial_route_from_message(message)
            origin = origin or city_origin
            destination = destination or city_destination

        if (origin and not destination) or (destination and not origin):
            return TravelSlots(
                intent=_infer_search_intent(message, current_intent=state.current_intent),
                origin=origin,
                destination=destination,
                travel_date=travel_date,
                needs_clarification=True,
            )

        if origin and destination and not travel_date and mentions_vague_travel_date(message):
            return TravelSlots(
                intent=_infer_search_intent(message, current_intent=state.current_intent),
                origin=origin,
                destination=destination,
                needs_clarification=True,
            )

        if travel_date and not origin and not destination:
            return TravelSlots(
                intent="book_flight" if state.current_intent == "book_flight" else "search_flights",
                travel_date=travel_date,
            )

        parsed_trip = parse_trip_type(message)
        parsed_return = parse_return_date(message)
        parsed_passengers = parse_passengers(message)
        parsed_time = parse_time_of_day(message)
        parsed_cabin = parse_cabin_class(message)
        if (
            not origin
            and not destination
            and any(
                value is not None
                for value in (
                    parsed_trip,
                    parsed_return,
                    parsed_passengers,
                    parsed_time,
                    parsed_cabin,
                )
            )
        ):
            return TravelSlots(
                intent="book_flight" if state.current_intent == "book_flight" else "search_flights",
                trip_type=parsed_trip,
                return_date=parsed_return,
                passengers=parsed_passengers,
                time_of_day=parsed_time,
                cabin_class=parsed_cabin,
            )

        if origin and destination:
            lowered = message.lower()
            intent = _infer_search_intent(message, current_intent=state.current_intent)
            return TravelSlots(
                intent=intent,
                origin=origin,
                destination=destination,
                travel_date=travel_date,
                trip_type=parse_trip_type(message),
                return_date=parse_return_date(message),
                passengers=parse_passengers(message),
                time_of_day=parse_time_of_day(message),
                cabin_class=parse_cabin_class(message),
            )

        if _is_vague_flight_request(message):
            if state.flight_search.destination and not state.flight_search.origin:
                return TravelSlots(
                    intent="search_flights",
                    destination=state.flight_search.destination,
                    needs_clarification=True,
                )
            if state.flight_search.origin and not state.flight_search.destination:
                return TravelSlots(
                    intent="search_flights",
                    origin=state.flight_search.origin,
                    needs_clarification=True,
                )

        if _is_greeting(message) or _is_vague_flight_request(message):
            return TravelSlots(
                intent=(
                    "greeting"
                    if _is_greeting(message)
                    else _infer_search_intent(message, current_intent=state.current_intent)
                ),
                needs_clarification=True,
            )

        return TravelSlots(needs_clarification=True)


class LlmNluExtractor:
    """Claude-backed NLU for production natural language understanding."""

    def __init__(
        self,
        settings: Settings,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        if not settings.anthropic_api_key:
            raise NluError("ANTHROPIC_API_KEY is required for LLM NLU.")

        self._settings = settings
        self._client = client or anthropic.Anthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.external_llm_timeout_seconds,
        )

    def extract(self, state: AgentState) -> TravelSlots:
        history = state.recent_conversation()
        user_prompt = (
            (f"Recent conversation (oldest first):\n{history}\n\n" if history else "")
            + f"Today: {clock.today().isoformat()} ({clock.today().strftime('%A')})\n"
            f"User message: {state.user_message}\n"
            f"Language hint: {state.language.value}\n"
            f"Known origin: {state.flight_search.origin or 'null'}\n"
            f"Known destination: {state.flight_search.destination or 'null'}\n"
            f"Known outbound date: {state.flight_search.date or 'null'}\n"
            f"Known trip type: {state.flight_search.trip_type or 'null'}\n"
            f"Known return date: {state.flight_search.return_date or 'null'}\n"
            f"{_screen_context(state)}"
            "Extract travel slots and the dialogue act from this message."
        )

        try:
            response = create_message(
                self._client,
                self._settings,
                component="understanding",
                system=NLU_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                max_tokens=1024,
                fast=True,
            )
        except anthropic.APITimeoutError as exc:
            raise NluError(
                f"LLM NLU timed out after {self._settings.external_llm_timeout_seconds} seconds.",
            ) from exc
        except TimeoutError as exc:
            raise NluError(
                f"LLM NLU timed out after {self._settings.external_llm_timeout_seconds} seconds.",
            ) from exc
        except anthropic.APIError as exc:
            raise NluUnavailableError(f"LLM NLU request failed: {type(exc).__name__}") from exc
        except DailyBudgetReached as exc:
            raise NluUnavailableError("Daily Claude budget reached.") from exc

        text_blocks = [block.text for block in response.content if block.type == "text"]
        if not text_blocks:
            raise NluError("LLM NLU returned no text content.")

        usage = getattr(response, "usage", None)
        if usage is not None:
            state.token_usage += int(getattr(usage, "input_tokens", 0) or 0)
            state.token_usage += int(getattr(usage, "output_tokens", 0) or 0)

        state.llm_call_count += 1
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise NluError("LLM NLU reply was cut off (max_tokens).")
        try:
            payload = extract_json_object("".join(text_blocks))
        except PlanningError as exc:
            raise NluError("LLM NLU returned invalid JSON.") from exc
        slots = parse_travel_slots_payload(_sanitize_dialogue_payload(payload))

        if slots.needs_clarification and slots.clarification_message:
            from app.agent.conversational_prompts import is_natural_clarification

            if not is_natural_clarification(slots.clarification_message):
                slots = slots.model_copy(update={"clarification_message": None})

        return slots


def get_nlu_extractor(
    *,
    settings: Settings | None = None,
    use_mock: bool | None = None,
) -> NluExtractor:
    """Return the configured NLU implementation."""
    resolved = settings or get_settings()
    mock = resolved.nlu_use_mock if use_mock is None else use_mock

    if mock:
        return MockNluExtractor()
    if not resolved.anthropic_api_key:
        raise NluError("ANTHROPIC_API_KEY is required when NLU_USE_MOCK=false.")

    return LlmNluExtractor(resolved)


def extract_travel_slots(
    state: AgentState,
    *,
    extractor: NluExtractor | None = None,
    settings: Settings | None = None,
) -> TravelSlots:
    """Run NLU on the current user turn."""
    resolved_extractor = extractor or get_nlu_extractor(settings=settings)
    with trace_span("nlu_extract", kind="nlu", message=state.user_message):
        try:
            slots = resolved_extractor.extract(state)
        except NluError as exc:
            if not isinstance(resolved_extractor, LlmNluExtractor):
                raise
            # Graceful degradation: keep the conversation working with heuristic NLU
            # when the LLM is unreachable (bad key, no credits, network, outage)
            # or returns output that cannot be parsed.
            _nlu_logger.warning(
                "nlu_llm_unavailable_fallback",
                extra={"event": "nlu_llm_unavailable_fallback", "issue": str(exc)},
            )
            note_fallback("understanding")
            slots = MockNluExtractor().extract(state)
            source = "rules"
        else:
            source = "claude" if isinstance(resolved_extractor, LlmNluExtractor) else "rules"
        enriched = enrich_travel_slots(state, slots)
        note_understanding(enriched, source=source)
        return enriched
