"""Keep what the user saw: chat messages and confirmed trips, stored with the conversation."""

from __future__ import annotations

import json
import re

from fastapi import HTTPException

from app.agent.state import AgentState, TripRecord, get_state_store
from app.guardrails.approval import parse_booking_approval
from app.models.approval import BookingApprovalPayload


def record_exchange(
    conversation_id: str,
    *,
    agent_text: str,
    user_text: str | None = None,
    flight_options: dict[str, object] | None = None,
    trip: TripRecord | None = None,
) -> None:
    store = get_state_store()
    state = store.get(conversation_id)
    if state is None:
        return
    if user_text:
        state.record_message("user", user_text)
    state.record_message("agent", agent_text, flight_options=flight_options)
    if trip is not None and all(existing.booking_id != trip.booking_id for existing in state.trips):
        state.trips.append(trip)
    store.save(state)


def pending_booking_from_json(raw: str | None) -> BookingApprovalPayload | None:
    if not raw:
        return None
    try:
        return parse_booking_approval(json.loads(raw))
    except (ValueError, TypeError):
        return None


def confirmed_trip(state: AgentState) -> TripRecord | None:
    """The trip that was just booked, built from the approval the user confirmed."""
    return trip_from_approval(
        pending_booking_from_json(state.user_context.get("last_approved")),
        state.booking.booking_id,
        return_booking_id=state.booking.return_booking_id,
        passengers=state.booking.passengers or None,
    )


def pending_booking(state: AgentState | None) -> BookingApprovalPayload | None:
    """The approval card the user is about to confirm (captured before it is cleared)."""
    if state is None or not state.pending_approval:
        return None
    try:
        return parse_booking_approval(state.pending_approval)
    except (ValueError, TypeError):
        return None


def trip_from_approval(
    payload: BookingApprovalPayload | None,
    booking_id: str | None,
    *,
    return_booking_id: str | None = None,
    passengers: list[str] | None = None,
) -> TripRecord | None:
    if payload is None or not booking_id:
        return None
    names = passengers if passengers is not None else payload.passengers
    back = payload.return_flight
    return TripRecord(
        booking_id=booking_id,
        flight_id=payload.flight.id,
        origin=payload.route.origin,
        destination=payload.route.destination,
        origin_city=payload.route.origin_city,
        destination_city=payload.route.destination_city,
        departure_time=payload.flight.departure_time,
        arrival_time=payload.flight.arrival_time,
        passenger=", ".join(names) or payload.passenger,
        passengers=list(names),
        return_flight_id=back.id if back else None,
        return_booking_id=return_booking_id,
        return_departure_time=back.departure_time if back else None,
        return_arrival_time=back.arrival_time if back else None,
        total_price=payload.total_price,
        currency=payload.currency,
    )


_NAME_OK = re.compile(r"^[^\W\d_][^\W\d_ '’.-]*(?:[ '’.-]+[^\W\d_]+)*\.?$")


def clean_passenger_names(names: list[str] | None) -> list[str] | None:
    """Validate names typed on the approval card; HTTP 400 on anything that is not a name."""
    if names is None:
        return None
    cleaned = [" ".join(name.split()) for name in names if name and name.strip()]
    for name in cleaned:
        if not 2 <= len(name) <= 80 or len(name.split()) < 2 or not _NAME_OK.match(name):
            raise HTTPException(
                status_code=400,
                detail="Enter each traveler's first and last name, as on the passport.",
            )
    return cleaned
