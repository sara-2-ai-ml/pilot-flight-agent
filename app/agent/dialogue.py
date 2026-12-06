"""Dialogue acts — what the user is *doing* with the conversation, not just the travel slots.

The slot NLU answers "where / when / how many". This module answers the questions
that come after the results are on screen:

- Which flight did they point at? ("the evening one", "the last one", "LH003", "18:00")
- Are they asking about the options? ("which one is fastest?", "is it direct?")
- Do they want to change something? ("a day later", "different destination",
  "I changed my mind", "cancel", "start over")

Claude (``LlmNluExtractor``) fills ``dialogue_act`` / ``flight_ref`` with the flights on
screen as context. The rules below are the offline fallback and the test oracle.
Whatever produced the reference, ``resolve_flight_reference`` checks it against the real
results: Pilot never books a flight the user did not single out.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from app.agent.state import AgentState
from app.core import clock
from app.models.agent import Language
from app.models.booking import BookingState
from app.models.flight import FlightOption
from app.models.nlu import FlightReference, TravelSlots

# Set for one turn when the user singled out a flight; read by the planner and the
# flight worker so the booking uses exactly that option.
CHOSEN_FLIGHT_KEY = "chosen_flight_id"

ResolveStatus = Literal["ok", "ambiguous", "not_found", "no_prices", "return_leg", "no_results"]


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


def _fold(text: str) -> str:
    """Lowercase and strip accents so 'mbrëmje' and 'mbremje' match the same rule."""
    normalized = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def _has(text: str, *phrases: str) -> bool:
    for phrase in phrases:
        if " " in phrase:
            if phrase in text:
                return True
        elif re.search(rf"\b{re.escape(phrase)}\b", text):
            return True
    return False


# ---------------------------------------------------------------------------
# Rule-based detection (fallback when Claude is unavailable, and in tests)
# ---------------------------------------------------------------------------

_CANCEL = (
    "cancel",
    "abort",
    "never mind",
    "nevermind",
    "forget it",
    "stop the booking",
    "don't book",
    "dont book",
    "do not book",
    "anulo",
    "ndalo",
    "mos e rezervo",
    "lere fare",
)
_NEW_SEARCH = (
    "start over",
    "start again",
    "new search",
    "from scratch",
    "reset",
    "fillo nga e para",
    "fillojme nga e para",
    "kerkim i ri",
    "kerko nga e para",
)
_CHANGE_MIND = (
    "changed my mind",
    "changed mind",
    "change my mind",
    "another flight",
    "different flight",
    "other flight",
    "something else",
    "not this one",
    "not that one",
    "ndryshova mendje",
    "kam ndryshuar mendje",
    "fluturim tjeter",
    "tjeter fluturim",
    "jo kete",
)
_CHANGE_DATES = (
    "change the date",
    "change date",
    "change dates",
    "change the dates",
    "different date",
    "different day",
    "another date",
    "another day",
    "other date",
    "other day",
    "new date",
    "ndrysho daten",
    "ndryshoj daten",
    "date tjeter",
    "dite tjeter",
    "dite tjeter",
)
_CHANGE_ROUTE = (
    "different destination",
    "another destination",
    "somewhere else",
    "change destination",
    "change the destination",
    "change origin",
    "change the origin",
    "different city",
    "another city",
    "destinacion tjeter",
    "ndrysho destinacionin",
    "qytet tjeter",
    "diku tjeter",
)

_SELECT_VERBS = (
    "take",
    "book",
    "choose",
    "pick",
    "go with",
    "i want",
    "i'd like",
    "id like",
    "i prefer",
    "prefer",
    "select",
    "hold",
    "reserve",
    "that one",
    "this one",
    "dua",
    "marr",
    "zgjedh",
    "rezervo",
    "preferoj",
)
_SELECT_NOUNS = ("one", "flight", "option", "ate", "fluturimin", "fluturimi", "opsionin")
_BROWSE_VERBS = ("show", "find", "search", "list", "any", "trego", "kerko", "gjej")

_QUESTION_STARTS = (
    "which",
    "what",
    "how",
    "when",
    "is",
    "are",
    "does",
    "do",
    "can",
    "cili",
    "cila",
    "sa",
    "kur",
)
# "Can I take the evening one?" is a request, not a question about the flights.
_POLITE_REQUEST = re.compile(
    r"\b(?:can|could|may)\s+(?:i|we|you)\s+(?:please\s+)?"
    r"(?:take|book|get|have|hold|reserve|choose|pick|go with)\b"
    r"|\bmund\s+(?:ta|te|të)\s+(?:rezervo|marr|zgjedh)",
)

_ORDINALS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("first", "1st", "e para", "i pari", "te parin", "te paren", "e paren"), 1),
    (("second", "2nd", "e dyta", "i dyti", "te dytin", "te dyten"), 2),
    (("third", "3rd", "e treta", "i treti", "te tretin", "te treten"), 3),
    (("fourth", "4th", "e katert", "i katerti"), 4),
    (("last", "e fundit", "i fundit", "te fundit"), -1),
)
_NOT_ORDINAL_CONTEXT = re.compile(
    r"\b(?:first|last)\s+(?:class|name|names|minute|time)\b|\bat\s+last\b|\blast\s+(?:week|month|year)\b"
    r"|\b(?:a|one|just a|wait a|hold on a)\s+sec(?:ond)?\b",
)
_OPTION_NUMBER = re.compile(r"\b(?:option|flight|number|nr|no\.?|opsioni|#)\s*#?(\d{1,2})\b")

_TIME_OF_DAY: tuple[tuple[tuple[str, ...], str], ...] = (
    (("morning", "mengjes", "mengjesit", "am flight"), "morning"),
    (("afternoon", "midday", "noon", "lunchtime", "pasdite", "pasdites", "pasditen", "dreke", "drekes"), "afternoon"),
    (("evening", "night", "tonight", "mbremje", "mbremjes", "darke", "darkes", "nate", "nates"), "evening"),
)

_SUPERLATIVES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("cheapest", "lowest price", "least expensive", "me i liri", "me e lira", "me lire"), "cheapest"),
    (
        (
            "fastest",
            "quickest",
            "shortest",
            "me i shpejti",
            "me e shpejta",
            "me shpejt",
            "me i shkurtri",
            "me e shkurtra",
        ),
        "shortest",
    ),
    (("longest", "slowest", "me i gjati", "me e gjata"), "longest"),
    (("earliest", "soonest", "me heret", "me i hershmi", "me e hershmja"), "earliest"),
    (("latest", "me vone", "me i voni", "me e vona"), "latest"),
)

_CLOCK_TIME = re.compile(r"(?<![\d:/-])(\d{1,2}):(\d{2})(?![\d:/-])")
_AM_PM_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b")
_HOUR_ONLY = re.compile(r"\b(?:at|ora|around|rreth)\s+(\d{1,2})\b(?!\s*(?:passenger|traveller|traveler|people|days?|ditë|dite))")

_TOPICS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("price", "cost", "how much", "expensive", "cheap", "cheapest", "fare", "kushton", "cmim", "cmimi", "lire"),
        "price",
    ),
    (("direct", "nonstop", "non-stop", "stop", "stops", "layover", "transit", "direkt", "ndalese", "ndalesa", "ndalesat", "tranzit"), "direct"),
    (
        (
            "how long",
            "duration",
            "fastest",
            "quickest",
            "shortest",
            "longest",
            "sa zgjat",
            "zgjat",
            "me i shpejti",
            "me e shpejta",
            "me shpejt",
        ),
        "duration",
    ),
    (("arrive", "arrives", "arrival", "land", "lands", "landing", "get there", "mberrin", "arrin", "zbret"), "arrival"),
    (("leave", "leaves", "depart", "departs", "departure", "take off", "niset", "nisja", "ikën", "iken"), "departure"),
)

_SHIFT_WORDS = {"a": 1, "one": 1, "1": 1, "two": 2, "2": 2, "three": 3, "3": 3, "nje": 1, "dy": 2, "tre": 3}
_DAY_SHIFT = re.compile(
    r"\b(a|one|two|three|1|2|3|nje|dy|tre)\s+(?:day|days|dite)\s+"
    r"(later|after|earlier|before|me vone|me pas|me heret|me perpara|para)\b",
)
_NEXT_DAY = ("next day", "the day after", "day after", "diten tjeter", "diten pas", "te nesermen e saj")
_DAY_BEFORE = ("the day before", "day before", "diten para", "diten me pare")


def _is_question(folded: str) -> bool:
    stripped = folded.strip()
    if stripped.endswith("?"):
        return True
    return any(stripped.startswith(start) for start in _QUESTION_STARTS) and len(stripped.split()) > 1


def _parse_ordinal(folded: str) -> int | None:
    cleaned = _NOT_ORDINAL_CONTEXT.sub(" ", folded)
    number = _OPTION_NUMBER.search(cleaned)
    if number:
        return int(number.group(1))
    for phrases, position in _ORDINALS:
        if _has(cleaned, *phrases):
            return position
    return None


def _parse_time_of_day(folded: str) -> str | None:
    for phrases, label in _TIME_OF_DAY:
        if _has(folded, *phrases):
            return label
    return None


def _parse_superlative(folded: str) -> str | None:
    for phrases, label in _SUPERLATIVES:
        if _has(folded, *phrases):
            return label
    return None


def _parse_clock(folded: str) -> str | None:
    match = _AM_PM_TIME.search(folded)
    if match:
        hour = int(match.group(1)) % 12
        if match.group(3) == "pm":
            hour += 12
        minute = match.group(2)
        return f"{hour:02d}:{minute}" if minute else f"{hour:02d}"
    match = _CLOCK_TIME.search(folded)
    if match and int(match.group(1)) < 24 and int(match.group(2)) < 60:
        return f"{int(match.group(1)):02d}:{match.group(2)}"
    match = _HOUR_ONLY.search(folded)
    if match and int(match.group(1)) < 24:
        return f"{int(match.group(1)):02d}"
    return None


def _parse_question_topic(folded: str) -> str:
    for phrases, topic in _TOPICS:
        if _has(folded, *phrases):
            return topic
    return "general"


def parse_date_shift(message: str) -> int | None:
    """'a day later' → +1, 'two days earlier' → -2, 'the next day' → +1."""
    folded = _fold(message)
    match = _DAY_SHIFT.search(folded)
    if match:
        amount = _SHIFT_WORDS[match.group(1)]
        direction = match.group(2)
        return amount if direction in ("later", "after", "me vone", "me pas") else -amount
    if _has(folded, *_NEXT_DAY):
        return 1
    if _has(folded, *_DAY_BEFORE):
        return -1
    return None


_RETURN_LEG = ("return", "way back", "flight back", "coming back", "fly back", "back home", "kthim", "kthimi", "kthimin", "kthimit", "ardhje", "ardhjen")
_OUTBOUND_LEG = ("outbound", "way there", "going out", "vajtje", "vajtjen", "vajtjes", "vajtja")


def _parse_leg(folded: str) -> str | None:
    if _has(folded, *_RETURN_LEG):
        return "return"
    if _has(folded, *_OUTBOUND_LEG):
        return "outbound"
    return None


_NAME_LEADS = re.compile(
    r"^(?:(?:the\s+)?(?:passenger|traveller|traveler)s?(?:'s)?(?:\s+names?)?(?:\s+(?:is|are))?\s*[:,-]?\s*"
    r"|(?:the\s+)?names?\s+(?:is|are)\s*:?\s*|names?\s*:\s*"
    r"|(?:it'?s|its|this is|for|book it for|put it under|under)\s+"
    r"|(?:emri|emrat)\s+(?:eshte|jane|është|janë)?\s*:?\s*|per\s+|për\s+)",
    re.IGNORECASE,
)
_NAME_SPLIT = re.compile(r"\s*(?:,|;|\n|&|\band\b|\bdhe\b|\be\b)\s*", re.IGNORECASE)
_NAME_TOKEN = re.compile(r"^[^\W\d_][^\W\d_'’.-]*(?:['’.-][^\W\d_]+)*\.?$")
_NOT_NAME_WORDS = {
    "book", "flight", "flights", "the", "one", "evening", "morning", "afternoon", "please", "yes", "no",
    "ok", "okay", "cancel", "pay", "seat", "return", "change", "date", "dates", "first", "last", "second",
    "thanks", "thank", "you", "trip", "ticket", "tickets", "fluturim", "fluturimin", "po", "jo", "faleminderit",
    "my", "mum", "mom", "dad", "wife", "husband", "me", "myself", "and", "with", "to", "from", "on", "at",
}


def parse_traveler_names(message: str) -> list[str]:
    """Full names from a reply like "Ana Krasniqi and Ben Hoxha"; [] when it is not a list of names.

    Each name needs a first and a last name (2-4 words) so ordinary replies never
    end up printed on a ticket.
    """
    text = " ".join(message.replace("\n", ", ").split()).strip(" .!")
    if not text or len(text) > 200 or any(char.isdigit() for char in text):
        return []
    text = _NAME_LEADS.sub("", text, count=1)
    names: list[str] = []
    for part in _NAME_SPLIT.split(text):
        part = part.strip(" .!:")
        if not part:
            continue
        tokens = part.split()
        if not 2 <= len(tokens) <= 4:
            return []
        if any(not _NAME_TOKEN.match(token) or _fold(token) in _NOT_NAME_WORDS for token in tokens):
            return []
        names.append(" ".join(token if not token.islower() and not token.isupper() else token.capitalize() for token in tokens))
    return names


def _approval_needs_names(state: AgentState) -> bool:
    approval = state.pending_approval
    if not isinstance(approval, dict) or "travelers" not in approval:
        return False
    return len(approval.get("passengers") or []) < int(approval.get("travelers") or 1)


def parse_flight_reference(message: str, *, flight_ids: list[str] | None = None) -> FlightReference | None:
    """Extract how the message points at a flight; None when it points at nothing."""
    from app.tools.flight_service import parse_flight_number

    folded = _fold(message)
    flight_id = parse_flight_number(message)
    if flight_id is None and flight_ids:
        compact = folded.replace(" ", "").upper()
        flight_id = next((fid for fid in flight_ids if fid.upper() in compact), None)

    reference = FlightReference(
        flight_id=flight_id,
        position=_parse_ordinal(folded),
        time_of_day=_parse_time_of_day(folded),
        departure_time=_parse_clock(folded),
        superlative=_parse_superlative(folded),
        leg=_parse_leg(folded),
    )
    return None if reference.is_empty else reference


def detect_dialogue_act(state: AgentState, slots: TravelSlots) -> TravelSlots:
    """Rule-based dialogue act on top of the slot NLU (offline fallback for Claude)."""
    message = state.user_message
    folded = _fold(message)
    if not folded.strip() or slots.intent == "flight_status":
        return slots

    has_results = bool(state.flight_search.results)
    gives_new_search_details = slots.has_route or bool(slots.origin or slots.destination)

    if _has(folded, *_NEW_SEARCH):
        return slots.model_copy(update={"dialogue_act": "new_search"})

    if _has(folded, *_CANCEL) and not gives_new_search_details:
        return slots.model_copy(update={"dialogue_act": "cancel"})

    if _approval_needs_names(state):
        names = parse_traveler_names(message)
        if names:
            return slots.model_copy(
                update={
                    "dialogue_act": "provide_passengers",
                    "passenger_names": names,
                    "origin": None,
                    "destination": None,
                    "needs_clarification": False,
                    "clarification_message": None,
                },
            )

    shift = parse_date_shift(message)
    if shift is not None and not slots.travel_date and state.flight_search.date:
        return slots.model_copy(update={"dialogue_act": "change_dates", "date_shift_days": shift})

    if _has(folded, *_CHANGE_DATES) and not slots.travel_date:
        return slots.model_copy(update={"dialogue_act": "change_dates"})

    if _has(folded, *_CHANGE_ROUTE) and not gives_new_search_details:
        return slots.model_copy(update={"dialogue_act": "change_route"})

    if not has_results or gives_new_search_details or slots.travel_date:
        if _has(folded, *_CHANGE_MIND):
            return slots.model_copy(update={"dialogue_act": "change_mind"})
        return slots

    ids = [option.id for option in state.flight_search.results + state.flight_search.return_results]
    reference = parse_flight_reference(message, flight_ids=ids)

    if _is_question(folded) and not _POLITE_REQUEST.search(folded):
        topic = _parse_question_topic(folded)
        if reference is not None or topic != "general":
            return _as_flight_turn(slots, "ask_about_flights", reference, topic)

    if _has(folded, *_CHANGE_MIND) and reference is None:
        return slots.model_copy(update={"dialogue_act": "change_mind"})

    if reference is None:
        return slots

    browsing = _has(folded, *_BROWSE_VERBS) and not _has(folded, "book", "rezervo")
    if browsing:
        return slots

    short_reply = len(folded.split()) <= 4
    if reference.flight_id or short_reply or _has(folded, *_SELECT_VERBS) or _has(folded, *_SELECT_NOUNS):
        return _as_flight_turn(slots, "select_flight", reference, None)
    return slots


def _as_flight_turn(
    slots: TravelSlots,
    act: str,
    reference: FlightReference | None,
    topic: str | None,
) -> TravelSlots:
    # A time-of-day here points at a listed flight; it is not a new search preference.
    return slots.model_copy(
        update={
            "dialogue_act": act,
            "flight_ref": reference,
            "question_topic": topic,
            "time_of_day": None,
            "needs_clarification": False,
            "clarification_message": None,
        },
    )


# ---------------------------------------------------------------------------
# Resolving a reference against the flights actually on screen
# ---------------------------------------------------------------------------


@dataclass
class ResolvedFlight:
    status: ResolveStatus
    option: FlightOption | None = None
    candidates: list[FlightOption] = field(default_factory=list)
    leg: Literal["outbound", "return"] = "outbound"


def _hhmm(value: str) -> str:
    if "T" in value:
        return value.split("T", maxsplit=1)[1][:5]
    return value[:5]


def _hour(value: str) -> int | None:
    try:
        return int(_hhmm(value)[:2])
    except ValueError:
        return None


def _minutes(option: FlightOption) -> int | None:
    try:
        start = datetime.fromisoformat(option.departure_time.replace("Z", ""))
        end = datetime.fromisoformat(option.arrival_time.replace("Z", ""))
    except ValueError:
        return None
    return int((end - start).total_seconds() // 60)


def _in_time_of_day(option: FlightOption, label: str) -> bool:
    hour = _hour(option.departure_time)
    if hour is None:
        return False
    if label == "morning":
        return hour < 12
    if label == "afternoon":
        return 12 <= hour < 17
    return hour >= 17


Leg = Literal["outbound", "return"]


def _leg_options(state: AgentState, leg: Leg) -> list[FlightOption]:
    return list(state.flight_search.return_results if leg == "return" else state.flight_search.results)


def resolve_flight_reference(
    state: AgentState,
    reference: FlightReference | None,
    *,
    leg: Leg | None = None,
) -> ResolvedFlight:
    """Map a reference to exactly one listed option, or explain why it cannot.

    ``leg`` picks the list (outbound by default). A flight id is looked up in both
    lists, so tapping a return card works whatever the conversation expected.
    """
    leg = leg or (reference.leg if reference and reference.leg else None) or "outbound"
    if not state.flight_search.results:
        return ResolvedFlight("no_results")

    if reference is not None and reference.flight_id:
        wanted = reference.flight_id.replace(" ", "").upper()
        owning_leg: Leg | None = None
        for candidate_leg in ("outbound", "return"):
            if any(option.id.upper() == wanted for option in _leg_options(state, candidate_leg)):  # type: ignore[arg-type]
                owning_leg = candidate_leg  # type: ignore[assignment]
                break
        if owning_leg is None:
            return ResolvedFlight("not_found", candidates=_leg_options(state, leg), leg=leg)
        leg = owning_leg

    results = _leg_options(state, leg)
    if not results:
        return ResolvedFlight("no_results", leg=leg)
    if reference is None or reference.is_empty:
        return ResolvedFlight("ambiguous", candidates=results, leg=leg)

    candidates = results
    if reference.flight_id:
        wanted = reference.flight_id.replace(" ", "").upper()
        candidates = [option for option in candidates if option.id.upper() == wanted]

    if reference.departure_time:
        wanted_time = reference.departure_time
        if len(wanted_time) == 2:
            candidates = [option for option in candidates if _hhmm(option.departure_time)[:2] == wanted_time]
        else:
            candidates = [option for option in candidates if _hhmm(option.departure_time) == wanted_time]
        if not candidates:
            return ResolvedFlight("not_found", candidates=results, leg=leg)

    if reference.time_of_day:
        candidates = [option for option in candidates if _in_time_of_day(option, reference.time_of_day)]
        if not candidates:
            return ResolvedFlight("not_found", candidates=results, leg=leg)

    if reference.superlative == "cheapest":
        if any(option.price is None for option in candidates):
            return ResolvedFlight("no_prices", candidates=candidates, leg=leg)
        lowest = min(option.price for option in candidates if option.price is not None)
        winners = [option for option in candidates if option.price == lowest]
        if len(winners) == 1:
            return ResolvedFlight("ok", option=winners[0], leg=leg)
        return ResolvedFlight("ambiguous", candidates=winners, leg=leg)
    if reference.superlative in ("earliest", "latest"):
        ordered = sorted(candidates, key=lambda option: option.departure_time)
        return ResolvedFlight("ok", option=ordered[0 if reference.superlative == "earliest" else -1], leg=leg)
    if reference.superlative in ("shortest", "longest"):
        timed = [(option, _minutes(option)) for option in candidates]
        timed = [(option, minutes) for option, minutes in timed if minutes is not None]
        if not timed:
            return ResolvedFlight("ambiguous", candidates=candidates, leg=leg)
        best = min(m for _, m in timed) if reference.superlative == "shortest" else max(m for _, m in timed)
        winners = [option for option, minutes in timed if minutes == best]
        if len(winners) == 1:
            return ResolvedFlight("ok", option=winners[0], leg=leg)
        return ResolvedFlight("ambiguous", candidates=winners, leg=leg)

    if reference.position is not None:
        # Ordinals count within the narrowed list ("the second morning flight").
        index = reference.position - 1 if reference.position > 0 else len(candidates) + reference.position
        if 0 <= index < len(candidates):
            return ResolvedFlight("ok", option=candidates[index], leg=leg)
        return ResolvedFlight("not_found", candidates=results, leg=leg)

    if len(candidates) == 1:
        return ResolvedFlight("ok", option=candidates[0], leg=leg)
    return ResolvedFlight("ambiguous", candidates=candidates, leg=leg)


# ---------------------------------------------------------------------------
# State transitions for each act
# ---------------------------------------------------------------------------


@dataclass
class DialogueOutcome:
    """What the agent loop should do after a dialogue act.

    ``reply`` ends the turn with that message. ``run_plan`` skips the slot
    clarification steps and executes the (already prepared) plan right away.
    ``refresh_search`` drops the stale results so the normal flow searches again.
    """

    reply: str | None = None
    run_plan: bool = False
    slot_updates: dict[str, object] = field(default_factory=dict)


def _sq(state: AgentState) -> bool:
    return state.language == Language.SQ


def _city(code: str | None) -> str:
    from app.agent.conversational_prompts import place_label

    return place_label(code) or code or ""


def _duration_label(minutes: int | None) -> str:
    if minutes is None:
        return "?"
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return f"{hours}h {rest:02d}m"
    return f"{hours}h" if hours else f"{rest}m"


def _option_label(option: FlightOption) -> str:
    return f"{_hhmm(option.departure_time)} ({option.id})"


def _join(labels: list[str], *, sq: bool) -> str:
    if len(labels) <= 1:
        return "".join(labels)
    conjunction = " dhe " if sq else " and "
    return ", ".join(labels[:-1]) + conjunction + labels[-1]


def _choices(options: list[FlightOption], *, sq: bool) -> str:
    return _join([_option_label(option) for option in options], sq=sq)


def invalidate_results(state: AgentState) -> None:
    """Drop results, choice and booking hold so the next plan runs a fresh search."""
    from app.agent.approval_flow import cancel_pending_approval
    from app.models.planning import Plan

    if state.pending_approval is not None:
        cancel_pending_approval(state)
    state.pending_approval = None
    state.plan = Plan()
    state.step_retry_counts.clear()
    state.booking = BookingState()
    state.flight_search.results = []
    state.flight_search.return_results = []
    state.flight_search.selected_option_id = None
    state.user_context.pop("awaiting", None)


def search_inputs_changed(state: AgentState, slots: TravelSlots) -> bool:
    """True when the user gave a route/date/trip detail that differs from the listed results."""
    if not state.flight_search.results:
        return False
    search = state.flight_search
    changes = (
        (slots.origin, search.origin),
        (slots.destination, search.destination),
        (slots.travel_date, search.date),
        (slots.return_date, search.return_date),
        (slots.passengers, search.passengers),
    )
    for new, current in changes:
        if new is None:
            continue
        if isinstance(new, str) and isinstance(current, str):
            if new.upper() != current.upper():
                return True
        elif new != current:
            return True
    if slots.trip_type and search.trip_type and slots.trip_type != search.trip_type:
        return True
    return False


def _shift_date(value: str, days: int) -> str | None:
    try:
        return (date.fromisoformat(value) + timedelta(days=days)).isoformat()
    except ValueError:
        return None


def _prepare_selection(state: AgentState, option: FlightOption) -> None:
    from app.agent.approval_flow import cancel_pending_approval
    from app.agent.planning import build_select_and_book_plan

    # Keep what the user already told us (return leg, names) across a switch.
    kept = state.booking.model_copy(deep=True)
    if state.pending_approval is not None:
        approval = state.pending_approval
        kept.passengers = kept.passengers or list(approval.get("passengers") or [])  # type: ignore[arg-type]
        return_flight = approval.get("return_flight")
        if isinstance(return_flight, dict) and not kept.return_choice:
            kept.return_choice = str(return_flight.get("id"))
        cancel_pending_approval(state)
    state.booking = BookingState(
        outbound_choice=option.id,
        return_choice=kept.return_choice,
        passengers=kept.passengers,
    )
    state.step_retry_counts.clear()
    state.user_context[CHOSEN_FLIGHT_KEY] = option.id
    state.current_intent = "book_flight"
    state.plan = build_select_and_book_plan(state.user_message.strip() or f"Book {option.id}")


def _unresolved_selection_reply(state: AgentState, resolved: ResolvedFlight, reference: FlightReference | None) -> str:
    sq = _sq(state)
    options = state.flight_search.results
    all_choices = _choices(options, sq=sq)

    if resolved.status == "no_results":
        if sq:
            return "Nuk kam ende fluturime në listë. Më thoni nga ku, për ku dhe kur, dhe ua gjej menjëherë."
        return "There's no list on screen yet — tell me where and when you'd like to fly and I'll find options."

    options = resolved.candidates if resolved.leg == "return" and resolved.candidates else options
    all_choices = _choices(options, sq=sq)

    if resolved.status == "no_prices":
        if sq:
            return (
                "Nuk mund t'i krahasoj çmimet ende — ky version ka vetëm oraret, ndaj opsionet ndryshojnë "
                f"vetëm nga ora. Nisen në {all_choices}. Cili ju përshtatet?"
            )
        return (
            "I can't compare prices yet — this version only has schedules, so the options differ by time. "
            f"They leave at {all_choices}. Which one suits you?"
        )

    if resolved.status == "return_leg":
        if sq:
            return (
                "Për momentin rezervoj vetëm fluturimin e vajtjes; kthimi vjen së shpejti. "
                f"Zgjidhni një nga vajtjet: {all_choices}."
            )
        return (
            "For now I can only book the outbound flight — return-leg booking is coming next. "
            f"Pick one of the outbound options: {all_choices}."
        )

    if resolved.status == "not_found":
        asked = (reference.flight_id or reference.departure_time or reference.time_of_day or "") if reference else ""
        asked_label = f" {asked}" if asked and len(asked) != 2 else ""
        if sq:
            return f"Nuk e shoh{asked_label} në këtë listë. Opsionet janë {all_choices} — cilin t'ju mbaj?"
        return f"I don't see{asked_label or ' that one'} in this list. Your options are {all_choices} — which one should I hold?"

    # ambiguous
    candidates = resolved.candidates or options
    if sq:
        return f"Përputhen {len(candidates)} fluturime: {_choices(candidates, sq=True)}. Cilin doni?"
    return f"{len(candidates)} flights match: {_choices(candidates, sq=False)}. Which one would you like?"


def answer_flight_question(state: AgentState, slots: TravelSlots) -> str:
    """Answer from the flights on screen — no new search, no guessing."""
    sq = _sq(state)
    options = state.flight_search.results
    destination = _city(state.flight_search.destination)
    topic = slots.question_topic or "general"
    reference = slots.flight_ref
    resolved = resolve_flight_reference(state, reference) if reference else None
    target = resolved.option if resolved and resolved.status == "ok" else None
    closing = " Cilin t'ju mbaj?" if sq else " Want me to hold one?"
    if target is not None:
        closing = " Ta mbaj këtë?" if sq else " Shall I hold it for you?"

    if topic == "price" or (reference and reference.superlative == "cheapest"):
        if not options or any(option.price is None for option in options):
            return _unresolved_selection_reply(state, ResolvedFlight("no_prices"), reference)
        travelers = max(1, state.flight_search.passengers or 1)
        per = " për person" if sq else " per traveler"
        if target is not None:
            if sq:
                return f"{target.id} kushton {_money(target)}{per}." + closing
            return f"{target.id} is {_money(target)}{per}." + closing
        listed = _join([f"{_hhmm(option.departure_time)} {_money(option)}" for option in options], sq=sq)
        cheapest = min(options, key=lambda option: option.price or 0)
        if sq:
            note = f" (× {travelers} udhëtarë)" if travelers > 1 else ""
            return f"Çmimet{per}{note}: {listed}. Më i liri është {cheapest.id} në {_hhmm(cheapest.departure_time)}." + closing
        note = f" (× {travelers} travelers)" if travelers > 1 else ""
        return f"Fares{per}{note}: {listed}. The cheapest is {cheapest.id} at {_hhmm(cheapest.departure_time)}." + closing

    if topic == "direct":
        if sq:
            return "Po — të gjitha këto janë fluturime direkte, pa ndalesa." + closing
        return "Yes — all of these are direct flights, no stops." + closing

    if topic == "arrival":
        if target is not None:
            if sq:
                return f"{target.id} mbërrin në {destination} në {_hhmm(target.arrival_time)}." + closing
            return f"{target.id} lands in {destination} at {_hhmm(target.arrival_time)}." + closing
        arrivals = _join(
            [f"{option.id} at {_hhmm(option.arrival_time)}" if not sq else f"{option.id} në {_hhmm(option.arrival_time)}" for option in options],
            sq=sq,
        )
        if sq:
            return f"Mbërritjet në {destination}: {arrivals}." + closing
        return f"Arrivals in {destination}: {arrivals}." + closing

    if topic == "departure" and target is not None:
        if sq:
            return f"{target.id} niset në {_hhmm(target.departure_time)}." + closing
        return f"{target.id} leaves at {_hhmm(target.departure_time)}." + closing

    if topic in ("duration", "general") or (reference and reference.superlative in ("shortest", "longest")):
        timed = [(option, _minutes(option)) for option in options]
        if target is not None:
            minutes = _minutes(target)
            if sq:
                return f"{target.id} zgjat {_duration_label(minutes)}." + closing
            return f"{target.id} takes {_duration_label(minutes)}." + closing
        known = [minutes for _, minutes in timed if minutes is not None]
        if known and len(set(known)) == 1:
            if sq:
                return (
                    f"Të gjitha zgjasin njësoj, rreth {_duration_label(known[0])} — ndryshon vetëm ora e nisjes: "
                    f"{_choices(options, sq=True)}." + closing
                )
            return (
                f"They all take the same time, about {_duration_label(known[0])} — only the departure time differs: "
                f"{_choices(options, sq=False)}." + closing
            )
        if known:
            fastest_minutes = min(known)
            fastest = [option for option, minutes in timed if minutes == fastest_minutes]
            if sq:
                return f"Më i shpejti është {fastest[0].id} ({_duration_label(fastest_minutes)}, nis në {_hhmm(fastest[0].departure_time)})." + closing
            return f"The fastest is {fastest[0].id} ({_duration_label(fastest_minutes)}, leaving at {_hhmm(fastest[0].departure_time)})." + closing

    if sq:
        return f"Opsionet janë {_choices(options, sq=True)}." + closing
    return f"Your options are {_choices(options, sq=False)}." + closing


def _is_round_trip(state: AgentState) -> bool:
    return bool(state.flight_search.return_results)


def _expected_leg(state: AgentState, reference: FlightReference | None) -> Leg:
    """Which list "the evening one" points at right now."""
    if reference is not None and reference.leg:
        return reference.leg
    booking = state.booking
    if (
        _is_round_trip(state)
        and state.pending_approval is None
        and booking.outbound_choice
        and not booking.return_choice
    ):
        return "return"
    return "outbound"


def _money(option: FlightOption) -> str:
    from app.guardrails.approval import format_money

    return format_money(option.price, option.currency)


def _pick_label(option: FlightOption) -> str:
    price = _money(option)
    return f"{_hhmm(option.departure_time)} ({option.id}{', ' + price if price else ''})"


def _handle_selection(state: AgentState, slots: TravelSlots) -> DialogueOutcome:
    sq = _sq(state)
    resolved = resolve_flight_reference(state, slots.flight_ref, leg=_expected_leg(state, slots.flight_ref))
    if resolved.status != "ok" or resolved.option is None:
        return DialogueOutcome(reply=_unresolved_selection_reply(state, resolved, slots.flight_ref))
    option = resolved.option

    if resolved.leg == "return":
        state.booking.return_choice = option.id
        if state.pending_approval is not None:
            from app.guardrails.approval import format_approval_message, set_approval_return_flight

            state.pending_approval = set_approval_return_flight(state, state.pending_approval, option)
            return DialogueOutcome(reply=format_approval_message(state.pending_approval))
        outbound_id = state.booking.outbound_choice
        outbound = next((item for item in state.flight_search.results if item.id == outbound_id), None)
        if outbound is not None:
            _prepare_selection(state, outbound)
            return DialogueOutcome(run_plan=True)
        choices = _join([_pick_label(item) for item in state.flight_search.results], sq=sq)
        if sq:
            return DialogueOutcome(reply=f"Kthimi me {option.id} në {_hhmm(option.departure_time)} u shënua. Cilin fluturim vajtjeje doni? {choices}.")
        return DialogueOutcome(reply=f"Return on {option.id} at {_hhmm(option.departure_time)} noted. Which flight out? {choices}.")

    needs_return = _is_round_trip(state) and not state.booking.return_choice and state.pending_approval is None
    if needs_return:
        state.booking.outbound_choice = option.id
        choices = _join([_pick_label(item) for item in state.flight_search.return_results], sq=sq)
        if sq:
            return DialogueOutcome(
                reply=f"Vajtja me {option.id} në {_hhmm(option.departure_time)} — në rregull. Tani kthimi: {choices}. Cilin doni?",
            )
        return DialogueOutcome(
            reply=f"Way out: {option.id} at {_hhmm(option.departure_time)}. Now the way back: {choices}. Which one?",
        )

    _prepare_selection(state, option)
    return DialogueOutcome(run_plan=True)


def _handle_passenger_names(state: AgentState, names: list[str]) -> DialogueOutcome:
    from app.guardrails.approval import format_money, parse_booking_approval, set_approval_passengers

    sq = _sq(state)
    if state.pending_approval is None:
        state.booking.passengers = names
        if sq:
            return DialogueOutcome(reply=f"Faleminderit — do t'i vendos në biletë: {_join(names, sq=True)}. Cilin fluturim doni?")
        return DialogueOutcome(reply=f"Thanks — I'll put {_join(names, sq=False)} on the ticket. Which flight would you like?")

    current = list(state.pending_approval.get("passengers") or [])  # type: ignore[arg-type]
    combined = (current + [name for name in names if name not in current]) if current else names
    state.pending_approval = set_approval_passengers(state.pending_approval, combined)
    approval = parse_booking_approval(state.pending_approval)
    state.booking.passengers = list(approval.passengers)
    who = _join(approval.passengers, sq=sq)

    if approval.names_missing:
        if sq:
            return DialogueOutcome(reply=f"Faleminderit, {who}. Më duhet edhe {approval.names_missing} emër tjetër.")
        more = "one more name" if approval.names_missing == 1 else f"{approval.names_missing} more names"
        return DialogueOutcome(reply=f"Thanks, {who}. I still need {more}.")

    total = format_money(approval.total_price, approval.currency)
    if sq:
        tail = f" Totali: {total}." if total else ""
        return DialogueOutcome(reply=f"Gati — biletat do jenë në emër të {who}.{tail} Shtyp **Pay & book** kur të jesh gati.")
    tail = f" Total {total}." if total else ""
    return DialogueOutcome(reply=f"All set — the tickets will be in the name of {who}.{tail} Tap **Pay & book** when you're ready.")


def handle_dialogue_act(state: AgentState, slots: TravelSlots) -> DialogueOutcome:
    """Turn a dialogue act into a state change and (maybe) a direct reply."""
    act = slots.dialogue_act
    sq = _sq(state)
    origin_city = _city(state.flight_search.origin)
    destination_city = _city(state.flight_search.destination)

    if act == "select_flight":
        return _handle_selection(state, slots)

    if act == "provide_passengers":
        return _handle_passenger_names(state, slots.passenger_names)

    if act == "ask_about_flights":
        if not state.flight_search.results:
            return DialogueOutcome(
                reply=_unresolved_selection_reply(state, ResolvedFlight("no_results"), slots.flight_ref),
            )
        return DialogueOutcome(reply=answer_flight_question(state, slots))

    if act == "cancel":
        had_request = state.pending_approval is not None
        from app.agent.conversation import release_flight_choice

        release_flight_choice(state)
        if sq:
            first = "E anulova kërkesën e rezervimit" if had_request else "Në rregull"
            return DialogueOutcome(reply=f"{first} — nuk është rezervuar asgjë. Më thoni kur të doni të vazhdojmë.")
        first = "I've cancelled the booking request" if had_request else "Okay"
        return DialogueOutcome(reply=f"{first} — nothing has been booked. Just tell me when you'd like to continue.")

    if act == "new_search":
        from app.agent.conversation import clear_travel_route, reset_for_new_search

        invalidate_results(state)
        reset_for_new_search(state)
        clear_travel_route(state)
        state.current_intent = "search_flights"
        if sq:
            return DialogueOutcome(reply="Fillojmë nga e para. Ku dëshironi të fluturoni, dhe kur?")
        return DialogueOutcome(reply="Let's start fresh. Where would you like to fly, and when?")

    if act == "change_dates":
        current = state.flight_search.date
        if slots.date_shift_days and current:
            shifted = _shift_date(current, slots.date_shift_days)
            if shifted is not None and shifted < clock.today().isoformat():
                if sq:
                    return DialogueOutcome(reply="Kjo datë do të ishte në të kaluarën. Cilën datë doni?")
                return DialogueOutcome(reply="That would be in the past. Which date would you like instead?")
            if shifted is not None:
                invalidate_results(state)
                state.current_intent = "search_flights"
                updates: dict[str, object] = {
                    "dialogue_act": None,
                    "travel_date": shifted,
                    "origin": state.flight_search.origin,
                    "destination": state.flight_search.destination,
                    "needs_clarification": False,
                    "clarification_message": None,
                }
                if state.flight_search.return_date:
                    updates["return_date"] = _shift_date(
                        state.flight_search.return_date,
                        slots.date_shift_days,
                    )
                return DialogueOutcome(slot_updates=updates)
        invalidate_results(state)
        state.flight_search.date = None
        state.flight_search.return_date = None
        state.current_intent = "search_flights"
        if not (origin_city and destination_city):
            if sq:
                return DialogueOutcome(reply="Sigurisht. Cilën datë doni?")
            return DialogueOutcome(reply="Sure. Which date would you like?")
        if sq:
            return DialogueOutcome(
                reply=f"Sigurisht — e njëjta rrugë, {origin_city} → {destination_city}. Cilën datë doni në vend të saj?",
            )
        return DialogueOutcome(
            reply=f"Sure — same route, {origin_city} → {destination_city}. Which date would you like instead?",
        )

    if act == "change_route":
        invalidate_results(state)
        state.flight_search.destination = None
        state.current_intent = "search_flights"
        if not origin_city:
            if sq:
                return DialogueOutcome(reply="Në rregull. Nga ku dhe për ku doni të fluturoni?")
            return DialogueOutcome(reply="No problem. Where would you like to fly from, and to?")
        if sq:
            return DialogueOutcome(reply=f"Në rregull. Nga {origin_city}, ku doni të shkoni në vend të saj?")
        return DialogueOutcome(reply=f"No problem. Flying from {origin_city} — where would you like to go instead?")

    return DialogueOutcome()
