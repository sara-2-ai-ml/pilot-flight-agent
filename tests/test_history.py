"""History and ownership: each user reaches only their own conversations (no IDOR).

Before login, any caller who knew a ``conversation_id`` could read or continue that
conversation and confirm its booking. These tests pin the fix, and the history
features that come with it (reopen a chat, list conversations, My trips).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.agent.state import AgentState, get_state_store
from app.config import Settings
from app.core import clock
from app.main import create_app


def _settings() -> Settings:
    return Settings(
        auth_enabled=True,
        auth_username="sara",
        auth_password="pilot-demo-password",
        rate_limit_enabled=False,
    )


def _date(days: int = 30) -> str:
    return (clock.today() + timedelta(days=days)).isoformat()


@pytest.fixture
def app():
    application = create_app(_settings())
    application.state.auth_store.ensure_user("mallory", "another-password")
    return application


@pytest.fixture
def sara(app) -> TestClient:
    client = TestClient(app)
    assert client.post("/auth/login", json={"username": "sara", "password": "pilot-demo-password"}).status_code == 200
    return client


@pytest.fixture
def mallory(app) -> TestClient:
    client = TestClient(app)
    assert client.post("/auth/login", json={"username": "mallory", "password": "another-password"}).status_code == 200
    return client


def _search(client: TestClient, conversation_id: str | None = None) -> str:
    response = client.post(
        "/chat",
        json={"message": f"Find flights from Tirana to Frankfurt on {_date()}", "conversation_id": conversation_id},
    )
    assert response.status_code == 200
    return response.json()["conversation_id"]


# -- ownership ----------------------------------------------------------------


def test_another_user_cannot_touch_my_conversation(sara: TestClient, mallory: TestClient) -> None:
    conversation_id = _search(sara)
    sara.post("/chat", json={"message": "the evening one", "conversation_id": conversation_id})

    attempts = [
        mallory.get(f"/conversations/{conversation_id}"),
        mallory.post("/chat", json={"message": "Book LH001", "conversation_id": conversation_id}),
        mallory.get(f"/approvals/pending?conversation_id={conversation_id}"),
        mallory.post("/approvals/confirm", json={"conversation_id": conversation_id}),
        mallory.post("/approvals/cancel", json={"conversation_id": conversation_id}),
        mallory.post(
            "/checkout/complete",
            json={
                "conversation_id": conversation_id,
                "cardholder_name": "Mallory",
                "card_number": "4242424242424242",
                "expiry": "12/30",
                "cvc": "123",
            },
        ),
        mallory.delete(f"/conversations/{conversation_id}"),
    ]
    assert [response.status_code for response in attempts] == [404] * len(attempts)
    # Indistinguishable from an id that does not exist.
    assert mallory.get("/conversations/does-not-exist").json() == attempts[0].json()

    # Sara's conversation is untouched: her held flight is still waiting for her.
    detail = sara.get(f"/conversations/{conversation_id}").json()
    assert detail["pending_approval"]["flight"]["id"] == "LH003"
    assert mallory.get("/conversations").json() == []


def test_a_new_conversation_id_is_claimed_by_whoever_uses_it_first(sara: TestClient, mallory: TestClient) -> None:
    assert _search(sara, "sara-chosen-id") == "sara-chosen-id"
    response = mallory.post("/chat", json={"message": "hello", "conversation_id": "sara-chosen-id"})
    assert response.status_code == 404


def test_conversations_from_before_login_are_not_handed_out(sara: TestClient) -> None:
    legacy = AgentState.new(conversation_id="legacy-conv", trace_id="t")
    get_state_store().save(legacy)  # stored before ownership existed: no owner
    assert sara.get("/conversations/legacy-conv").status_code == 404
    assert sara.post("/chat", json={"message": "hi", "conversation_id": "legacy-conv"}).status_code == 404


# -- history ------------------------------------------------------------------


def test_a_conversation_can_be_reopened_with_its_messages(sara: TestClient) -> None:
    conversation_id = _search(sara)
    sara.post("/chat", json={"message": "which one is the fastest?", "conversation_id": conversation_id})

    detail = sara.get(f"/conversations/{conversation_id}").json()
    roles = [message["role"] for message in detail["messages"]]
    assert roles == ["user", "agent", "user", "agent"]
    assert detail["messages"][0]["text"].startswith("Find flights from Tirana")
    assert detail["messages"][1]["flight_options"]["outbound"][0]["id"] == "LH001"
    assert detail["messages"][3]["flight_options"] is None
    assert detail["title"] == "Tirana → Frankfurt"
    assert detail["trip"]["origin"] == "TIA" and detail["trip"]["date"] == _date()
    assert detail["status"] == "flights_found"


def test_conversation_list_is_newest_first(sara: TestClient) -> None:
    first = _search(sara)
    second = sara.post("/chat", json={"message": "I'd like to fly somewhere warm"}).json()["conversation_id"]
    sara.post("/chat", json={"message": "which one is the fastest?", "conversation_id": first})

    listed = sara.get("/conversations").json()
    assert [item["conversation_id"] for item in listed] == [first, second]
    assert listed[0]["title"] == "Tirana → Frankfurt" and listed[0]["subtitle"] == _date()
    assert listed[1]["title"] == "I'd like to fly somewhere warm"


def test_confirmed_booking_shows_up_in_my_trips(sara: TestClient) -> None:
    conversation_id = _search(sara)
    sara.post("/chat", json={"message": "the evening one", "conversation_id": conversation_id})
    confirmed = sara.post(
        "/approvals/confirm",
        json={"conversation_id": conversation_id, "passengers": ["Sara Resulaj"]},
    )
    assert confirmed.status_code == 200 and confirmed.json()["success"] is True

    trips = sara.get("/trips").json()
    assert len(trips) == 1
    trip = trips[0]
    assert trip["conversation_id"] == conversation_id
    assert (trip["flight_id"], trip["origin"], trip["destination"]) == ("LH003", "TIA", "FRA")
    assert trip["departure_time"].startswith(f"{_date()}T18:00")
    assert trip["booking_id"]

    listed = sara.get("/conversations").json()
    assert listed[0]["status"] == "booked"
    detail = sara.get(f"/conversations/{conversation_id}").json()
    assert detail["messages"][-1]["role"] == "agent"


def test_mock_checkout_also_records_the_trip(sara: TestClient) -> None:
    conversation_id = _search(sara)
    sara.post("/chat", json={"message": "the first one", "conversation_id": conversation_id})
    paid = sara.post(
        "/checkout/complete",
        json={
            "conversation_id": conversation_id,
            "cardholder_name": "Sara",
            "card_number": "4242 4242 4242 4242",
            "expiry": "12/30",
            "cvc": "123",
            "passengers": ["Sara Resulaj"],
        },
    )
    assert paid.status_code == 200
    assert [trip["flight_id"] for trip in sara.get("/trips").json()] == ["LH001"]


def test_deleting_a_conversation_removes_it(sara: TestClient) -> None:
    conversation_id = _search(sara)
    assert sara.delete(f"/conversations/{conversation_id}").status_code == 204
    assert sara.get(f"/conversations/{conversation_id}").status_code == 404
    assert sara.get("/conversations").json() == []
