"""Pilot remembers the user's usual departure airport — and asks before using it."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.agent.preferences import UserPreferences, get_preference_store
from app.config import Settings
from app.core import clock
from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app(Settings(flight_api_use_mock=True, planner_use_mock=True, nlu_use_mock=True)))


def _date(days: int = 21) -> str:
    return (clock.today() + timedelta(days=days)).isoformat()


def _search(client: TestClient, origin: str, destination: str) -> dict:
    return client.post("/chat", json={"message": f"Find flights from {origin} to {destination} on {_date()}"}).json()


def test_home_airport_needs_evidence_and_no_tie() -> None:
    assert UserPreferences().home_airport is None
    assert UserPreferences(origins={"TIA": 1}).home_airport is None  # one search isn't a habit
    assert UserPreferences(origins={"TIA": 2}).home_airport == "TIA"
    assert UserPreferences(origins={"TIA": 2, "PRN": 2}).home_airport is None  # tie: don't guess
    assert UserPreferences(origins={"TIA": 3, "PRN": 1}).home_airport == "TIA"


def test_searches_are_learned_and_can_be_seen_and_forgotten() -> None:
    client = _client()
    assert client.get("/me/preferences").json() == {"home_airport": None, "home_airport_city": None, "searches": 0}

    _search(client, "TIA", "FRA")
    _search(client, "TIA", "FCO")

    prefs = client.get("/me/preferences").json()
    assert prefs == {"home_airport": "TIA", "home_airport_city": "Tirana", "searches": 2}

    assert client.delete("/me/preferences").status_code == 204
    assert client.get("/me/preferences").json()["home_airport"] is None


def test_pilot_offers_the_usual_airport_and_uses_it_on_yes() -> None:
    client = _client()
    _search(client, "TIA", "FRA")
    _search(client, "TIA", "VIE")

    first = client.post("/chat", json={"message": f"dua te shkoj ne Rome me {_date()}"}).json()
    assert first["message"].startswith("Zakonisht niseni nga aeroporti TIA (Tiranë)")
    assert "për në Romë" in first["message"]

    second = client.post("/chat", json={"message": "po", "conversation_id": first["conversation_id"]}).json()
    assert second["flight_options"]["origin"] == "TIA"
    assert second["flight_options"]["destination"] == "FCO"


def test_saying_no_or_naming_a_city_overrides_the_usual_airport() -> None:
    client = _client()
    _search(client, "TIA", "FRA")
    _search(client, "TIA", "VIE")

    first = client.post("/chat", json={"message": f"I want to fly to Rome on {_date()}"}).json()
    assert first["message"].startswith("You usually fly from Tirana — use it again to Rome?")

    second = client.post("/chat", json={"message": "Pristina", "conversation_id": first["conversation_id"]}).json()
    assert second["flight_options"]["origin"] == "PRN"

    other = client.post("/chat", json={"message": f"I want to fly to Rome on {_date()}"}).json()
    declined = client.post("/chat", json={"message": "no", "conversation_id": other["conversation_id"]}).json()
    assert "flight_options" not in declined
    assert "TIA" not in declined["message"] and "Tirana" not in declined["message"]


def test_no_offer_when_the_destination_is_the_usual_airport() -> None:
    client = _client()
    _search(client, "TIA", "FRA")
    _search(client, "TIA", "VIE")

    reply = client.post("/chat", json={"message": f"I want to fly to Tirana on {_date()}"}).json()["message"]
    assert "usually" not in reply.lower()


def test_preferences_belong_to_each_user() -> None:
    store = get_preference_store()
    store.record_search("user-a", origin="TIA")
    store.record_search("user-a", origin="TIA")
    assert store.get("user-a").home_airport == "TIA"
    assert store.get("user-b").home_airport is None
