"""A price question lists the flights and points out the cheapest — the customer chooses."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.config import Settings
from app.core import clock
from app.main import create_app

_SQ_MONTHS = ["janar", "shkurt", "mars", "prill", "maj", "qershor", "korrik", "gusht", "shtator", "tetor", "nëntor", "dhjetor"]


def _client() -> TestClient:
    return TestClient(create_app(Settings(flight_api_use_mock=True, planner_use_mock=True, nlu_use_mock=True)))


def _day():
    return clock.today() + timedelta(days=30)


def test_cheapest_request_lists_flights_and_points_out_the_cheapest_without_picking_it() -> None:
    body = _client().post(
        "/chat", json={"message": f"Book the cheapest flight TIA to FRA on {_day().isoformat()}"}
    ).json()

    assert "pending_approval" not in body  # nothing is chosen for the customer
    assert body["flight_options"]["focus"] == "cheapest"
    assert "Cheapest: LH" in body["message"]
    assert "The choice is yours" in body["message"]


def test_price_question_is_remembered_until_the_search_runs() -> None:
    client = _client()
    day = _day()
    first = client.post(
        "/chat",
        json={"message": f"Gjej fluturimin me te lire nga Tirana ne Rome me {day.day} {_SQ_MONTHS[day.month - 1]} {day.year}"},
    ).json()
    assert "flight_options" not in first  # Pilot first asks about the trip

    second = client.post(
        "/chat", json={"message": "vajtje, 1 person", "conversation_id": first["conversation_id"]}
    ).json()
    assert second["flight_options"]["focus"] == "cheapest"
    assert second["flight_options"]["date"] == day.isoformat()  # "1 person" is not a date
    assert "Më i liri" in second["message"]


def test_plain_search_has_no_price_focus() -> None:
    body = _client().post("/chat", json={"message": f"Find flights TIA to FRA on {_day().isoformat()}"}).json()
    assert body["flight_options"].get("focus") is None
