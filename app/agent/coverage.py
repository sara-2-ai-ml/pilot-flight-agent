"""Pilot's coverage: Europe only, and honest about nearest airports.

Runs right after the message is understood, before anything is searched:

* A place outside Europe ("Toronto") → a clear reply that Pilot covers Europe only for
  now, with what it *can* do — instead of asking "where from?" again.
* An airport code that isn't a covered European airport → dropped, same reply.
* A European town without an airport ("Lushnjë") → the nearest airport is used and Pilot
  says so once: "Lushnja nuk ka aeroport — po përdor Tiranën (rreth 75 km)."
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.agent.state import AgentState, Language
from app.core.europe_airports import (
    CITY_ALIASES,
    city_name,
    find_outside_europe_place,
    find_towns_in_text,
    is_covered_airport,
    nearest_airport_for_town,
    normalize_place,
)
from app.models.nlu import TravelSlots

# user_context keys (values are strings: user_context is dict[str, str]).
AIRPORT_NOTES_KEY = "airport_notes"  # notes for this turn's reply, "\n"-separated
NOTED_TOWNS_KEY = "airport_noted_towns"  # towns already explained in this conversation

_EUROPE_EXAMPLES_SQ = "Romë, Londër, Vjenë ose Stamboll"
_EUROPE_EXAMPLES_EN = "Rome, London, Vienna or Istanbul"


@dataclass
class CoverageResult:
    slots: TravelSlots
    reply: str | None = None  # set when Pilot can't continue (outside Europe)
    notes: list[str] = field(default_factory=list)
    outside_side: str | None = None  # "origin" / "destination" the non-European place was for


def _albanian(state: AgentState) -> bool:
    return state.language == Language.SQ


def _display_town(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split())


def outside_europe_message(state: AgentState, place: str) -> str:
    if _albanian(state):
        return (
            f"Për momentin Pilot rezervon vetëm fluturime brenda Evropës, kështu që {place} "
            f"nuk mbulohet ende. Mund të të ndihmoj me çdo destinacion evropian — "
            f"p.sh. {_EUROPE_EXAMPLES_SQ}. Ku dëshiron të shkosh?"
        )
    return (
        f"Right now Pilot only books flights within Europe, so {place} isn't covered yet. "
        f"I can help with any European destination — for example {_EUROPE_EXAMPLES_EN}. "
        "Where would you like to go?"
    )


def shared_airport_message(state: AgentState, towns: list[str], code: str) -> str:
    sq = _albanian(state)
    airport_city = city_name(code, albanian=sq) or code
    joiner = " dhe " if sq else " and "
    names = joiner.join(_display_town(t) for t in towns)
    if sq:
        if len(towns) == 1:
            return (
                f"Aeroporti më i afërt për {names} është {airport_city} — i njëjti aeroport si në anën tjetër "
                "të udhëtimit, kështu që s'ka fluturim për këtë rrugë. Nga do të nisesh, ose ku dëshiron të fluturosh?"
            )
        return (
            f"{names} përdorin të njëjtin aeroport ({airport_city}), kështu që s'ka fluturim mes tyre. "
            "Ku dëshiron të fluturosh — p.sh. Romë apo Londër?"
        )
    if len(towns) == 1:
        return (
            f"The nearest airport to {names} is {airport_city} — the same airport as the other end of the trip, "
            "so there's no flight for this route. Where would you like to fly from or to?"
        )
    return (
        f"{names} use the same airport ({airport_city}), so there's no flight between them. "
        "Where would you like to fly — Rome or London, for example?"
    )


def _nearest_note(state: AgentState, town: str, code: str, distance_km: int | None) -> str:
    airport_city = city_name(code, albanian=_albanian(state)) or code
    if _albanian(state):
        distance = f" (rreth {distance_km} km larg)" if distance_km else ""
        return f"{_display_town(town)} nuk ka aeroport, ndaj po përdor aeroportin më të afërt: {airport_city}{distance}."
    distance = f" (about {distance_km} km away)" if distance_km else ""
    return f"{_display_town(town)} has no airport, so I'm using the nearest one: {airport_city}{distance}."


def _is_known_city(name: str) -> bool:
    return normalize_place(name) in CITY_ALIASES


def apply_coverage(state: AgentState, slots: TravelSlots) -> CoverageResult:
    """Keep only covered European airports; explain nearest airports; flag non-Europe."""
    updates: dict[str, object] = {}
    outside: str | None = slots.outside_europe_place or find_outside_europe_place(state.user_message)
    outside_side: str | None = None
    if outside:
        mentioned_as_origin = slots.origin_place and normalize_place(slots.origin_place) == normalize_place(outside)
        outside_side = "origin" if mentioned_as_origin else "destination"

    for side in ("origin", "destination"):
        code = getattr(slots, side)
        if code and not is_covered_airport(code):
            updates[side] = None
            outside_side = outside_side or side
            if outside is None:
                outside = getattr(slots, f"{side}_place") or code.upper()
    if outside and outside_side and outside_side not in updates:
        # Don't let a guessed airport stand in for a place Pilot doesn't cover.
        updates[outside_side] = None

    notes: list[str] = []
    already = set(filter(None, state.user_context.get(NOTED_TOWNS_KEY, "").split("|")))

    def note_town(town: str, code: str, distance: int | None) -> None:
        key = normalize_place(town)
        if key in already:
            return
        already.add(key)
        notes.append(_nearest_note(state, town, code, distance))

    # Towns Pilot knows (works with or without Claude).
    resolved_codes = {code for code in (slots.origin, slots.destination) if code and is_covered_airport(code)}
    for _position, town in find_towns_in_text(state.user_message):
        nearest = nearest_airport_for_town(town)
        if nearest and nearest.airport in resolved_codes:
            note_town(town, nearest.airport, nearest.distance_km)

    # Towns only Claude knows ("Bad Kissingen" → FRA): no distance, still honest.
    for side in ("origin", "destination"):
        place = getattr(slots, f"{side}_place")
        code = updates.get(side, getattr(slots, side))
        if (
            place
            and code
            and getattr(slots, f"{side}_has_no_airport")
            and not _is_known_city(place)
            and nearest_airport_for_town(place) is None
        ):
            note_town(place, str(code), None)

    if already:
        state.user_context[NOTED_TOWNS_KEY] = "|".join(sorted(already))

    new_slots = slots.model_copy(update=updates) if updates else slots
    reply = outside_europe_message(state, outside) if outside else None

    return CoverageResult(slots=new_slots, reply=reply, notes=notes, outside_side=outside_side if outside else None)


def with_airport_notes(state: AgentState, message: str) -> str:
    """Put this turn's nearest-airport notes in front of the reply (once)."""
    notes = state.user_context.pop(AIRPORT_NOTES_KEY, "")
    if not notes:
        return message
    return f"{notes}\n\n{message}" if message else notes
