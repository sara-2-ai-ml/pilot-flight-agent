"""History endpoints — the signed-in user's conversations and booked trips.

GET    /conversations          list, newest first
GET    /conversations/{id}     messages + trip context, to reopen a chat after refresh
DELETE /conversations/{id}     remove one conversation
GET    /trips                  every confirmed booking ("My trips")
POST   /trips/{booking_id}/cancel   cancel a booking (both legs); the UI asks first
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from app.agent.conversational_prompts import place_label
from app.agent.state import AgentState, TranscriptEntry, TripRecord, get_state_store, utc_now_iso
from app.api.auth import current_user
from app.api.ownership import authorize_conversation
from app.auth.store import AuthUser

router = APIRouter(tags=["history"])

ConversationStatus = Literal["booked", "awaiting_approval", "flights_found", "planning"]


class ConversationListItem(BaseModel):
    conversation_id: str
    title: str
    subtitle: str | None = None
    status: ConversationStatus
    updated_at: str
    message_count: int


class TripContext(BaseModel):
    origin: str | None = None
    destination: str | None = None
    date: str | None = None
    return_date: str | None = None
    passengers: int | None = None


class ConversationDetail(BaseModel):
    conversation_id: str
    title: str
    status: ConversationStatus
    messages: list[TranscriptEntry]
    pending_approval: dict[str, object] | None = None
    trip: TripContext
    trips: list[TripRecord]


class TripListItem(TripRecord):
    conversation_id: str


def _title(state: AgentState) -> str:
    search = state.flight_search
    if search.origin and search.destination:
        origin = place_label(search.origin) or search.origin
        destination = place_label(search.destination) or search.destination
        return f"{origin} → {destination}"
    first_user = next((entry.text for entry in state.transcript if entry.role == "user"), "")
    first_user = " ".join(first_user.split())
    if first_user:
        return first_user if len(first_user) <= 48 else first_user[:47].rstrip() + "…"
    return "New conversation"


def _subtitle(state: AgentState) -> str | None:
    search = state.flight_search
    if not search.date:
        return None
    if search.return_date:
        return f"{search.date} – {search.return_date}"
    return search.date


def _status(state: AgentState) -> ConversationStatus:
    if state.trips:
        return "booked"
    if state.pending_approval:
        return "awaiting_approval"
    if state.flight_search.results:
        return "flights_found"
    return "planning"


@router.get("/conversations", response_model=list[ConversationListItem])
def list_conversations(
    user: AuthUser = Depends(current_user),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[ConversationListItem]:
    items: list[ConversationListItem] = []
    for summary in get_state_store().list_for_user(user.id, limit=limit):
        state = summary.state
        items.append(
            ConversationListItem(
                conversation_id=state.conversation_id,
                title=_title(state),
                subtitle=_subtitle(state),
                status=_status(state),
                updated_at=summary.updated_at,
                message_count=len(state.transcript),
            ),
        )
    return items


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str,
    request: Request,
    user: AuthUser = Depends(current_user),
) -> ConversationDetail:
    state = authorize_conversation(request, user, conversation_id)
    assert state is not None
    search = state.flight_search
    return ConversationDetail(
        conversation_id=state.conversation_id,
        title=_title(state),
        status=_status(state),
        messages=state.transcript,
        pending_approval=state.pending_approval,
        trip=TripContext(
            origin=search.origin,
            destination=search.destination,
            date=search.date,
            return_date=search.return_date,
            passengers=search.passengers,
        ),
        trips=state.trips,
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    request: Request,
    user: AuthUser = Depends(current_user),
) -> Response:
    authorize_conversation(request, user, conversation_id)
    get_state_store().delete(conversation_id)
    return Response(status_code=204)


@router.get("/trips", response_model=list[TripListItem])
def list_trips(user: AuthUser = Depends(current_user)) -> list[TripListItem]:
    trips: list[TripListItem] = []
    for summary in get_state_store().list_for_user(user.id, limit=200):
        for trip in summary.state.trips:
            trips.append(TripListItem(conversation_id=summary.state.conversation_id, **trip.model_dump()))
    trips.sort(key=lambda trip: trip.departure_time)
    return trips


class CancelTripResponse(BaseModel):
    trip: TripListItem
    message: str


@router.post("/trips/{booking_id}/cancel", response_model=CancelTripResponse)
def cancel_trip(
    booking_id: str,
    request: Request,
    user: AuthUser = Depends(current_user),
) -> CancelTripResponse:
    """Cancel one of the user's bookings. Someone else's booking id answers 404."""
    from app.tools.booking_service import BookingService

    store = get_state_store()
    for summary in store.list_for_user(user.id, limit=200):
        state = summary.state
        trip = next((item for item in state.trips if item.booking_id == booking_id), None)
        if trip is None:
            continue
        if trip.status != "cancelled":
            service = BookingService(settings=request.app.state.settings)
            for leg_id in filter(None, (trip.booking_id, trip.return_booking_id)):
                service.cancel_booking(leg_id, state=state)
            trip.status = "cancelled"
            trip.cancelled_at = utc_now_iso()
            message = f"Booking {trip.booking_id} has been cancelled."
            if trip.return_booking_id:
                message = f"Booking {trip.booking_id} and return {trip.return_booking_id} have been cancelled."
            state.record_message("agent", message)
            store.save(state)
        else:
            message = f"Booking {trip.booking_id} was already cancelled."
        return CancelTripResponse(
            trip=TripListItem(conversation_id=state.conversation_id, **trip.model_dump()),
            message=message,
        )
    raise HTTPException(status_code=404, detail="Booking not found.")
