"""NLU domain models — extracted travel slots from user messages."""

from typing import Literal

from pydantic import BaseModel, Field

DialogueAct = Literal[
    "select_flight",
    "ask_about_flights",
    "change_mind",
    "change_dates",
    "change_route",
    "cancel",
    "new_search",
    "provide_passengers",
]
"""What the user is doing with the conversation, beyond the travel slots.

- select_flight: picks one of the flights on screen ("the evening one", "LH003").
- ask_about_flights: asks about the flights on screen ("which is fastest?").
- change_mind: drops the current choice but keeps the results ("another flight").
- change_dates: wants different dates (optionally "a day later" via date_shift_days).
- change_route: wants a different origin/destination without naming it yet.
- cancel: stops the current booking request.
- new_search: wants to start over from scratch.
- provide_passengers: gives the travelers' names for the booking waiting for approval.
"""

QuestionTopic = Literal["duration", "arrival", "departure", "direct", "price", "general"]


class FlightReference(BaseModel):
    """How the user pointed at a flight that is already on screen.

    Every field is optional; the resolver combines whichever ones are present
    and never guesses when the reference does not single out one flight.
    """

    flight_id: str | None = None
    position: int | None = None  # 1-based; -1 means "the last one"
    time_of_day: Literal["morning", "afternoon", "evening"] | None = None
    departure_time: str | None = None  # "HH:MM", or "HH" when only the hour is known
    superlative: Literal["earliest", "latest", "shortest", "longest", "cheapest"] | None = None
    leg: Literal["outbound", "return"] | None = None  # "the evening return", "vajtja e mëngjesit"

    @property
    def is_empty(self) -> bool:
        return not any(
            (self.flight_id, self.position, self.time_of_day, self.departure_time, self.superlative),
        )


class TravelSlots(BaseModel):
    """Structured travel parameters understood from natural language."""

    intent: str = "search_flights"
    origin: str | None = None
    destination: str | None = None
    travel_date: str | None = None
    trip_type: str | None = None
    return_date: str | None = None
    passengers: int | None = None
    time_of_day: str | None = None
    airline_preference: str | None = None
    cabin_class: str | None = None
    needs_clarification: bool = False
    clarification_message: str | None = None
    dialogue_act: DialogueAct | None = None
    flight_ref: FlightReference | None = None
    question_topic: QuestionTopic | None = None
    date_shift_days: int | None = Field(default=None, ge=-30, le=30)
    passenger_names: list[str] = Field(default_factory=list)
    # Coverage (Pilot flies inside Europe only, for now).
    origin_place: str | None = None  # the place as the user named it ("Lushnjë")
    destination_place: str | None = None
    origin_has_no_airport: bool = False  # True when origin is the nearest airport to that place
    destination_has_no_airport: bool = False
    outside_europe_place: str | None = None  # a non-European place the user asked for ("Toronto")

    @property
    def has_route(self) -> bool:
        return bool(self.origin and self.destination)
