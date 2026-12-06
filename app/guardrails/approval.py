"""Human approval queue for WRITE worker actions."""

from __future__ import annotations

from app.agent.state import AgentState
from app.models.approval import ApprovalFlight, ApprovalRoute, BookingApprovalPayload
from app.models.flight import FlightOption
from app.models.planning import PlanStep
from app.mcp.servers.airports import get_airport_info
from app.tools.booking_service import parse_passenger_name

APPROVAL_STATUS = "pending_approval"
APPROVAL_CANCELLED_STATUS = "cancelled"


class ApprovalValidationError(ValueError):
    """Raised when a WRITE action cannot be queued for approval."""


def _selected_flight_option(state: AgentState, flight_id: str) -> FlightOption | None:
    for option in state.flight_search.results:
        if option.id == flight_id:
            return option
    return None


def _build_route(state: AgentState, flight_id: str) -> ApprovalRoute:
    selected = _selected_flight_option(state, flight_id)
    origin = (state.flight_search.origin or (selected.origin if selected else "") or "UNK").upper()
    destination = (
        state.flight_search.destination or (selected.destination if selected else "") or "UNK"
    ).upper()
    travel_date = state.flight_search.date or ""
    if not travel_date and selected is not None and "T" in selected.departure_time:
        travel_date = selected.departure_time.split("T", maxsplit=1)[0]
    if not travel_date:
        travel_date = "unknown"

    origin_info = get_airport_info(origin) if origin != "UNK" else {}
    destination_info = get_airport_info(destination) if destination != "UNK" else {}

    return ApprovalRoute(
        origin=origin,
        destination=destination,
        date=travel_date,
        origin_city=origin_info.get("city"),
        destination_city=destination_info.get("city"),
    )


def _build_flight(state: AgentState, flight_id: str) -> ApprovalFlight:
    selected = _selected_flight_option(state, flight_id)
    if selected is not None:
        return ApprovalFlight(
            id=selected.id,
            carrier=selected.carrier,
            origin=selected.origin,
            destination=selected.destination,
            departure_time=selected.departure_time,
            arrival_time=selected.arrival_time,
            price=selected.price,
        )

    origin = (state.flight_search.origin or flight_id[:3]).upper()
    destination = (state.flight_search.destination or flight_id[:3]).upper()
    travel_date = state.flight_search.date or ""
    return ApprovalFlight(
        id=flight_id,
        carrier=flight_id[:2] if len(flight_id) >= 2 else "LH",
        origin=origin,
        destination=destination,
        departure_time=travel_date,
        arrival_time=travel_date,
    )


def _return_option(state: AgentState) -> FlightOption | None:
    """The return leg for a round trip: the one the user chose, else the first listed.

    The approval card always shows both legs, so even a default return is something
    the user sees and approves (or changes) before anything is booked.
    """
    returns = state.flight_search.return_results
    if not returns:
        return None
    chosen = state.booking.return_choice
    if chosen:
        for option in returns:
            if option.id.upper() == chosen.upper():
                return option
    return returns[0]


def _as_approval_flight(option: FlightOption) -> ApprovalFlight:
    return ApprovalFlight(
        id=option.id,
        carrier=option.carrier,
        origin=option.origin,
        destination=option.destination,
        departure_time=option.departure_time,
        arrival_time=option.arrival_time,
        price=option.price,
    )


def _initial_passengers(state: AgentState) -> list[str]:
    if state.booking.passengers:
        return list(state.booking.passengers)
    named = parse_passenger_name(state.user_message)
    return [] if named == "Guest Passenger" else [named]


def price_total(payload: BookingApprovalPayload) -> float | None:
    """Fare for every traveler on every leg; None when any leg has no fare."""
    legs = [payload.flight] + ([payload.return_flight] if payload.return_flight else [])
    if any(leg.price is None for leg in legs):
        return None
    return round(sum(leg.price or 0 for leg in legs) * payload.travelers, 2)


def build_create_booking_approval(state: AgentState, step: PlanStep) -> dict[str, object]:
    """Build the full approval payload for a pending booking request."""
    flight_id = state.flight_search.selected_option_id
    if flight_id is None:
        raise ApprovalValidationError(
            "No validated flight selected. Validate options before booking.",
        )

    travelers = max(1, state.flight_search.passengers or 1)
    passengers = _initial_passengers(state)[:travelers]
    return_option = _return_option(state)
    flight = _build_flight(state, flight_id)
    payload = BookingApprovalPayload(
        action="create_booking",
        step_id=step.id,
        worker=step.worker.value,
        conversation_id=state.conversation_id,
        passenger=", ".join(passengers) or "Guest Passenger",
        route=_build_route(state, flight_id),
        flight=flight,
        return_flight=_as_approval_flight(return_option) if return_option else None,
        travelers=travelers,
        passengers=passengers,
        currency=next(
            (option.currency for option in state.flight_search.results if option.currency),
            None,
        ),
    )
    payload.total_price = price_total(payload)
    return payload.model_dump()


def set_approval_passengers(payload: dict[str, object], names: list[str]) -> dict[str, object]:
    """Put the travelers' names on a pending approval (one per traveler)."""
    approval = parse_booking_approval(payload)
    cleaned = [" ".join(name.split()) for name in names if name and name.strip()]
    approval.passengers = cleaned[: approval.travelers]
    approval.passenger = ", ".join(approval.passengers) or "Guest Passenger"
    return approval.model_dump()


def set_approval_return_flight(state: AgentState, payload: dict[str, object], option: FlightOption) -> dict[str, object]:
    """Swap the return leg on a pending approval and re-price it."""
    approval = parse_booking_approval(payload)
    approval.return_flight = _as_approval_flight(option)
    approval.total_price = price_total(approval)
    return approval.model_dump()


def format_money(amount: float | None, currency: str | None) -> str:
    if amount is None:
        return ""
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(currency or "", f"{currency or ''} ")
    return f"{symbol}{amount:,.0f}" if float(amount).is_integer() else f"{symbol}{amount:,.2f}"


def parse_booking_approval(payload: dict[str, object]) -> BookingApprovalPayload:
    """Parse a stored pending approval payload."""
    return BookingApprovalPayload.model_validate(payload)


def format_approval_message(payload: dict[str, object]) -> str:
    """Return a user-facing message for one queued approval."""
    action = payload.get("action")
    if action == "create_booking":
        approval = parse_booking_approval(payload)
        route = approval.route
        flight = approval.flight
        route_label = f"{route.origin} → {route.destination} on {route.date}"
        if route.origin_city and route.destination_city:
            route_label = (
                f"{route.origin_city} ({route.origin}) → "
                f"{route.destination_city} ({route.destination}) on {route.date}"
            )
        message = (
            f"Booking approval required: {route_label} | "
            f"{flight.id} dep {flight.departure_time}"
        )
        if approval.return_flight is not None:
            message += f" | return {approval.return_flight.id} dep {approval.return_flight.departure_time}"
        travelers = "1 traveler" if approval.travelers == 1 else f"{approval.travelers} travelers"
        message += f" | {travelers}"
        if approval.total_price is not None:
            message += f" | total {format_money(approval.total_price, approval.currency)}"
        if approval.names_missing:
            ask = (
                "Who's flying? Send me the full name on the passport."
                if approval.travelers == 1
                else f"Who's flying? Send me the {approval.travelers} full names, as on the passports."
            )
            return f"{message}. {ask}"
        return f"{message} for {approval.passenger}. Confirm to create the reservation."
    return "Approval required before this action can proceed."


def queue_step_for_approval(state: AgentState, step: PlanStep) -> str:
    """Queue one WRITE plan step for human approval without side effects."""
    if step.action != "create_booking":
        raise ApprovalValidationError(f"Unsupported approval action '{step.action}'.")

    payload = build_create_booking_approval(state, step)
    state.pending_approval = payload
    return format_approval_message(payload)
