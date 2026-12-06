"""Complete booking: fares, traveler names, the return leg, and cancellation."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.agent.loop import run_chat
from app.agent.state import InMemoryStateStore
from app.config import Settings
from app.core import clock
from app.main import create_app
from app.models.booking import BookingStatus
from app.tools.booking_store import BookingStore
from app.tools.flight_client import mock_flight_options


def _date(days: int) -> str:
    return (clock.today() + timedelta(days=days)).isoformat()


class _Chat:
    def __init__(self) -> None:
        self.store = InMemoryStateStore()
        self.conversation_id: str | None = None
        self.state = None

    def say(self, message: str) -> str:
        state, reply = run_chat(
            user_message=message,
            trace_id="trace-booking",
            conversation_id=self.conversation_id,
            store=self.store,
            settings=Settings(nlu_use_mock=True, planner_use_mock=True),
        )
        self.conversation_id = state.conversation_id
        self.state = state
        return reply

    @property
    def approval(self) -> dict | None:
        return self.state.pending_approval if self.state else None


# -- fares --------------------------------------------------------------------


def test_mock_fares_are_deterministic_and_shaped_like_real_pricing() -> None:
    day = _date(30)
    first = mock_flight_options(origin="TIA", destination="FRA", travel_date=day)
    again = mock_flight_options(origin="TIA", destination="FRA", travel_date=day)
    assert [option.price for option in first] == [option.price for option in again]
    assert all(option.currency == "EUR" and str(int(option.price)).endswith("9") for option in first)
    morning, _, evening = first
    assert evening.price > morning.price  # evening demand
    last_minute = mock_flight_options(origin="TIA", destination="FRA", travel_date=_date(3))
    assert last_minute[0].price > morning.price  # close to departure costs more
    long_haul = mock_flight_options(origin="TIA", destination="JFK", travel_date=day)
    assert long_haul[0].price > 2 * morning.price


def test_results_and_questions_show_fares() -> None:
    chat = _Chat()
    reply = chat.say(f"Find flights from Tirana to Frankfurt on {_date(30)}")
    assert "€" in reply
    answer = chat.say("how much does it cost?")
    cheapest = min(chat.state.flight_search.results, key=lambda option: option.price)
    assert f"The cheapest is {cheapest.id}" in answer


def test_total_covers_every_traveler_and_both_legs() -> None:
    chat = _Chat()
    chat.say(f"Find flights from TIA to FRA on {_date(30)} round-trip returning {_date(37)} for 2 passenger(s).")
    chat.say("the morning one")
    chat.say("the evening return")
    approval = chat.approval
    assert approval is not None
    expected = (approval["flight"]["price"] + approval["return_flight"]["price"]) * 2
    assert approval["total_price"] == expected
    assert approval["travelers"] == 2


# -- traveler names -----------------------------------------------------------


@pytest.fixture
def held() -> _Chat:
    chat = _Chat()
    chat.say(f"Find flights from TIA to FRA on {_date(30)} one-way for 2 passenger(s).")
    reply = chat.say("the evening one")
    assert "Who's flying?" in reply
    assert chat.approval["passengers"] == []
    return chat


def test_pilot_collects_names_in_chat(held: _Chat) -> None:
    reply = held.say("Ana Krasniqi")
    assert "one more name" in reply
    reply = held.say("ben hoxha")
    assert held.approval["passengers"] == ["Ana Krasniqi", "Ben Hoxha"]
    assert "Ana Krasniqi and Ben Hoxha" in reply and "Pay & book" in reply


def test_both_names_at_once_in_albanian(held: _Chat) -> None:
    held.say("Emrat janë Ana Krasniqi dhe Ben Hoxha")
    assert held.approval["passengers"] == ["Ana Krasniqi", "Ben Hoxha"]


def test_ordinary_replies_are_not_taken_as_names(held: _Chat) -> None:
    held.say("the morning one")  # switches flight, keeps the card open
    assert held.approval["flight"]["id"] == "LH001"
    assert held.approval["passengers"] == []


def test_names_survive_switching_flights(held: _Chat) -> None:
    held.say("Ana Krasniqi and Ben Hoxha")
    held.say("actually the morning one")
    assert held.approval["flight"]["id"] == "LH001"
    assert held.approval["passengers"] == ["Ana Krasniqi", "Ben Hoxha"]


def test_nothing_is_booked_without_every_name(held: _Chat) -> None:
    from app.agent.approval_flow import confirm_pending_approval

    held.say("Ana Krasniqi")
    message, success = confirm_pending_approval(held.state)
    assert success is False
    assert "1 traveler" in message or "full name" in message
    assert held.state.pending_approval is not None
    assert held.state.booking.booking_id is None


# -- the return leg -----------------------------------------------------------


@pytest.fixture
def round_trip() -> _Chat:
    chat = _Chat()
    chat.say(f"Find flights from TIA to FRA on {_date(30)} round-trip returning {_date(37)}.")
    assert chat.state.flight_search.return_results
    return chat


def test_round_trip_asks_for_the_way_back_before_holding(round_trip: _Chat) -> None:
    reply = round_trip.say("the morning one")
    assert round_trip.approval is None
    assert "way back" in reply and "LH011" in reply
    round_trip.say("the evening one")  # now means the return
    assert round_trip.approval["flight"]["id"] == "LH001"
    assert round_trip.approval["return_flight"]["id"] == "LH013"


def test_tapping_a_return_card_first_asks_for_the_way_out(round_trip: _Chat) -> None:
    reply = round_trip.say("Book LH012")
    assert round_trip.approval is None
    assert "Which flight out?" in reply
    round_trip.say("Book LH003")
    assert round_trip.approval["flight"]["id"] == "LH003"
    assert round_trip.approval["return_flight"]["id"] == "LH012"


def test_switching_the_return_reprices_and_keeps_names(round_trip: _Chat) -> None:
    round_trip.say("the morning one")
    round_trip.say("the morning return")
    round_trip.say("Ana Krasniqi")
    before = round_trip.approval["total_price"]
    round_trip.say("actually the evening return")
    approval = round_trip.approval
    assert approval["return_flight"]["id"] == "LH013"
    assert approval["passengers"] == ["Ana Krasniqi"]
    assert approval["total_price"] > before


def test_one_shot_round_trip_shows_a_return_on_the_card() -> None:
    chat = _Chat()
    chat.say(f"Book flights TIA to FRA on {_date(30)} round-trip returning {_date(37)} for Ana Krasniqi")
    approval = chat.approval
    assert approval["return_flight"]["id"] == "LH011"
    assert approval["passengers"] == ["Ana Krasniqi"]


# -- API: confirm, My trips, cancel --------------------------------------------


def _settings() -> Settings:
    return Settings(
        auth_enabled=True,
        auth_username="sara",
        auth_password="pilot-demo-password",
        rate_limit_enabled=False,
    )


@pytest.fixture
def app():
    application = create_app(_settings())
    application.state.auth_store.ensure_user("mallory", "another-password")
    return application


def _client(app, username: str, password: str) -> TestClient:
    client = TestClient(app)
    assert client.post("/auth/login", json={"username": username, "password": password}).status_code == 200
    return client


@pytest.fixture
def sara(app) -> TestClient:
    return _client(app, "sara", "pilot-demo-password")


def _book_round_trip(client: TestClient) -> tuple[str, dict]:
    conversation_id = client.post(
        "/chat",
        json={"message": f"Find flights from TIA to FRA on {_date(30)} round-trip returning {_date(37)} for 2 passenger(s)."},
    ).json()["conversation_id"]
    for message in ("the evening one", "the first return"):
        client.post("/chat", json={"message": message, "conversation_id": conversation_id})
    confirmed = client.post(
        "/approvals/confirm",
        json={"conversation_id": conversation_id, "passengers": ["Sara Resulaj", "Ana Krasniqi"]},
    )
    assert confirmed.status_code == 200 and confirmed.json()["success"] is True
    return conversation_id, client.get("/trips").json()[0]


def test_confirm_needs_names_from_chat_or_card(sara: TestClient) -> None:
    conversation_id = sara.post("/chat", json={"message": f"Find flights from TIA to FRA on {_date(30)}"}).json()[
        "conversation_id"
    ]
    sara.post("/chat", json={"message": "the first one", "conversation_id": conversation_id})
    response = sara.post("/approvals/confirm", json={"conversation_id": conversation_id})
    assert response.status_code == 200 and response.json()["success"] is False
    assert sara.get("/trips").json() == []

    bad = sara.post("/approvals/confirm", json={"conversation_id": conversation_id, "passengers": ["R2D2"]})
    assert bad.status_code == 400


def test_round_trip_is_booked_as_two_legs_with_names_and_total(sara: TestClient) -> None:
    _, trip = _book_round_trip(sara)
    assert trip["flight_id"] == "LH003" and trip["return_flight_id"] == "LH011"
    assert trip["passengers"] == ["Sara Resulaj", "Ana Krasniqi"]
    assert trip["booking_id"] != trip["return_booking_id"]
    assert trip["total_price"] and trip["currency"] == "EUR"
    assert trip["status"] == "confirmed"

    store = BookingStore()
    outbound = store.get(trip["booking_id"])
    back = store.get(trip["return_booking_id"])
    assert outbound.passenger == back.passenger == "Sara Resulaj, Ana Krasniqi"


def test_names_come_from_the_approved_card_not_the_last_message(sara: TestClient) -> None:
    conversation_id = sara.post("/chat", json={"message": f"Find flights from TIA to FRA on {_date(30)}"}).json()[
        "conversation_id"
    ]
    sara.post("/chat", json={"message": "the first one", "conversation_id": conversation_id})
    sara.post("/chat", json={"message": "Ana Krasniqi", "conversation_id": conversation_id})
    sara.post("/chat", json={"message": "is it direct?", "conversation_id": conversation_id})
    sara.post("/approvals/confirm", json={"conversation_id": conversation_id})
    trip = sara.get("/trips").json()[0]
    assert trip["passengers"] == ["Ana Krasniqi"]
    assert BookingStore().get(trip["booking_id"]).passenger == "Ana Krasniqi"


def test_cancelling_a_trip_cancels_both_legs_once(sara: TestClient, app) -> None:
    conversation_id, trip = _book_round_trip(sara)

    mallory = _client(app, "mallory", "another-password")
    assert mallory.post(f"/trips/{trip['booking_id']}/cancel").status_code == 404
    assert sara.post("/trips/BK-NOPE/cancel").status_code == 404

    cancelled = sara.post(f"/trips/{trip['booking_id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["trip"]["status"] == "cancelled"
    assert sara.get("/trips").json()[0]["status"] == "cancelled"

    store = BookingStore()
    for booking_id in (trip["booking_id"], trip["return_booking_id"]):
        assert store.get(booking_id).status == BookingStatus.CANCELLED
    audits = [entry.action.value for entry in store.list_audit(booking_id=trip["booking_id"])]
    assert audits.count("cancel") == 1

    again = sara.post(f"/trips/{trip['booking_id']}/cancel")
    assert "already cancelled" in again.json()["message"]
    assert [entry.action.value for entry in store.list_audit(booking_id=trip["booking_id"])].count("cancel") == 1

    detail = sara.get(f"/conversations/{conversation_id}").json()
    assert detail["messages"][-1]["text"].startswith(f"Booking {trip['booking_id']} and return")
