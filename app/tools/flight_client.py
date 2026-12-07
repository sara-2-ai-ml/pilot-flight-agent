"""Flight API client interface — workers depend on this, not a specific provider."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Protocol

from app.core import clock
from app.core.airport_time import local_arrival
from app.core.europe_airports import EUROPE_AIRPORTS
from app.config import FlightApiProvider, Settings, get_settings
from app.models.flight import FlightOption, FlightStatusInfo


class FlightApiError(Exception):
    """Raised when a flight data provider cannot fulfill a request."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        self.code = code
        super().__init__(message)


def normalize_travel_date(travel_date: str | None) -> str:
    """Return an API-compatible YYYY-MM-DD date."""
    if travel_date and len(travel_date) == 10 and travel_date[4] == "-" and travel_date[7] == "-":
        return travel_date
    return clock.today().isoformat()


def mock_flight_status(*, flight_number: str, travel_date: str) -> FlightStatusInfo:
    """Deterministic mock status for local development and tests."""
    return FlightStatusInfo(
        flight_number=flight_number.upper(),
        date=travel_date,
        origin="FRA",
        destination="JFK",
        scheduled_departure=f"{travel_date}T10:00",
        scheduled_arrival=f"{travel_date}T13:30",
        status="On Time",
    )


# Approximate airport coordinates for realistic mock durations (lat, lon).
_MOCK_AIRPORT_COORDS: dict[str, tuple[float, float]] = {
    "TIA": (41.41, 19.72), "FRA": (50.03, 8.57), "MUC": (48.35, 11.79), "BER": (52.37, 13.50),
    "FCO": (41.80, 12.25), "CDG": (49.01, 2.55), "BRU": (50.90, 4.48), "ATH": (37.94, 23.94),
    "JFK": (40.64, -73.78), "LHR": (51.47, -0.45), "VIE": (48.11, 16.57), "ZRH": (47.46, 8.55),
}
_MOCK_DEPARTURE_SLOTS = ((6, 30), (12, 15), (18, 0))
_DEFAULT_BLOCK_MINUTES = 135


def _coords(code: str) -> tuple[float, float] | None:
    if code in _MOCK_AIRPORT_COORDS:  # original demo values keep fares stable
        return _MOCK_AIRPORT_COORDS[code]
    found = EUROPE_AIRPORTS.get(code)
    return (found.lat, found.lon) if found else None


def _mock_block_minutes(origin: str, destination: str) -> int:
    """Gate-to-gate time from great-circle distance (cruise ~800 km/h + 30 min taxi/climb)."""
    if {origin, destination} == {"TIA", "FRA"}:
        return _DEFAULT_BLOCK_MINUTES
    start, end = _coords(origin), _coords(destination)
    if start is None or end is None:
        return _DEFAULT_BLOCK_MINUTES
    lat1, lon1, lat2, lon2 = map(math.radians, (*start, *end))
    hav = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    distance_km = 2 * 6371 * math.asin(math.sqrt(hav))
    minutes = distance_km / 800 * 60 + 30
    return max(45, int(round(minutes / 5) * 5))


MOCK_CURRENCY = "EUR"


def mock_fare(*, block_minutes: int, departure: datetime) -> float:
    """Deterministic demo fare per traveler, shaped like real pricing.

    Longer flights cost more, evening departures are in higher demand, and fares
    climb as the travel date gets close. Prices end in 9, as airlines like.
    """
    base = 39 + block_minutes * 0.62
    hour = departure.hour
    demand = 0.92 if hour < 9 else (1.0 if hour < 15 else 1.12)
    days_ahead = (departure.date() - clock.today()).days
    if days_ahead < 7:
        urgency = 1.35
    elif days_ahead < 21:
        urgency = 1.12
    elif days_ahead < 60:
        urgency = 1.0
    else:
        urgency = 0.94
    raw = base * demand * urgency
    return float(int(raw // 10) * 10 + 9)


def mock_flight_options(
    *,
    origin: str,
    destination: str,
    travel_date: str | None,
) -> list[FlightOption]:
    """Deterministic mock results for local development and tests.

    Durations follow route distance, departure slots shift per route, and the
    two directions of a route get different flight numbers.
    """
    date_label = normalize_travel_date(travel_date)
    base_day = date.fromisoformat(date_label)
    block = _mock_block_minutes(origin, destination)
    route_shift = 0 if (origin, destination) == ("TIA", "FRA") else ((7 * ord(origin[0]) + ord(origin[2]) + 3 * ord(destination[1])) % 6) * 20 + 10
    number_base = 0 if origin >= destination else 10

    options: list[FlightOption] = []
    for index, (hour, minute) in enumerate(_MOCK_DEPARTURE_SLOTS, start=1):
        departure = datetime.combine(base_day, time(hour, minute)) + timedelta(minutes=route_shift)
        arrival = local_arrival(departure, origin=origin, destination=destination, block_minutes=block)
        options.append(
            FlightOption(
                id=f"LH{number_base + index:03d}",
                origin=origin,
                destination=destination,
                departure_time=departure.strftime("%Y-%m-%dT%H:%M"),
                arrival_time=arrival.strftime("%Y-%m-%dT%H:%M"),
                price=mock_fare(block_minutes=block, departure=departure),
                currency=MOCK_CURRENCY,
            ),
        )
    return options


class FlightApiClient(Protocol):
    """Provider-agnostic flight data access used by workers and services."""

    def search_schedules(
        self,
        *,
        origin: str,
        destination: str,
        from_date: str,
        direct_flights: bool = True,
    ) -> list[FlightOption]:
        """Return normalized flight options for a route and date."""

    def get_flight_status(
        self,
        *,
        flight_number: str,
        date: str,
    ) -> FlightStatusInfo | None:
        """Return normalized operational status for one flight number."""


class MockFlightApiClient:
    """In-memory flight provider for tests and local development."""

    def search_schedules(
        self,
        *,
        origin: str,
        destination: str,
        from_date: str,
        direct_flights: bool = True,
    ) -> list[FlightOption]:
        return mock_flight_options(
            origin=origin.upper(),
            destination=destination.upper(),
            travel_date=from_date,
        )

    def get_flight_status(
        self,
        *,
        flight_number: str,
        date: str,
    ) -> FlightStatusInfo | None:
        return mock_flight_status(
            flight_number=flight_number.replace(" ", "").upper(),
            travel_date=date,
        )


def create_flight_api_client(
    settings: Settings | None = None,
    *,
    flight_client: FlightApiClient | None = None,
) -> FlightApiClient:
    """Build the configured flight provider implementation."""
    if flight_client is not None:
        return flight_client

    resolved = settings or get_settings()
    if resolved.flight_api_use_mock:
        return MockFlightApiClient()

    if resolved.flight_api_provider == FlightApiProvider.AVIATIONSTACK:
        from app.tools.aviationstack_client import AviationStackFlightApiClient

        return AviationStackFlightApiClient(settings=resolved)

    from app.tools.lufthansa_client import LufthansaFlightApiClient

    return LufthansaFlightApiClient(settings=resolved)
