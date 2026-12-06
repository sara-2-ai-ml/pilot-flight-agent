"""Flight times are local to each airport; durations and mock arrivals respect that."""

from datetime import datetime

from app.core.airport_time import flight_duration_minutes, local_arrival
from app.models.flight import FlightOption
from app.tools.flight_client import mock_flight_options


def test_westbound_arrival_is_in_destination_local_time() -> None:
    # 10:00 in Tirana (UTC+1 in winter) = 09:00 UTC; + 10h flying = 19:00 UTC = 14:00 in New York.
    arrival = local_arrival(datetime(2027, 1, 15, 10, 0), origin="TIA", destination="JFK", block_minutes=600)
    assert arrival == datetime(2027, 1, 15, 14, 0)


def test_eastbound_arrival_can_land_the_next_day() -> None:
    arrival = local_arrival(datetime(2027, 1, 15, 20, 0), origin="JFK", destination="TIA", block_minutes=540)
    assert arrival == datetime(2027, 1, 16, 11, 0)


def test_daylight_saving_is_respected() -> None:
    # In July Tirana is UTC+2 and London UTC+1: a 2h45m flight gains one clock hour back.
    arrival = local_arrival(datetime(2027, 7, 1, 9, 0), origin="TIA", destination="LHR", block_minutes=165)
    assert arrival == datetime(2027, 7, 1, 10, 45)


def test_duration_uses_both_time_zones() -> None:
    assert flight_duration_minutes(
        origin="TIA", destination="JFK", departure_time="2027-01-15T10:00", arrival_time="2027-01-15T14:00"
    ) == 600
    assert flight_duration_minutes(
        origin="TIA", destination="FRA", departure_time="2027-01-15T06:30", arrival_time="2027-01-15T08:45"
    ) == 135


def test_duration_unknown_when_airport_or_data_is_unknown() -> None:
    assert flight_duration_minutes(
        origin="TIA", destination="XXX", departure_time="2027-01-15T10:00", arrival_time="2027-01-15T14:00"
    ) is None
    assert flight_duration_minutes(
        origin="TIA", destination="FRA", departure_time="2027-01-15T10:00", arrival_time="2027-01-15T08:00"
    ) is None
    assert flight_duration_minutes(
        origin="TIA", destination="FRA", departure_time="soon", arrival_time="later"
    ) is None


def test_flight_option_fills_duration_and_keeps_an_explicit_one() -> None:
    computed = FlightOption(
        id="LH1", origin="TIA", destination="JFK",
        departure_time="2027-01-15T10:00", arrival_time="2027-01-15T14:00",
    )
    explicit = FlightOption(
        id="LH2", origin="TIA", destination="JFK",
        departure_time="2027-01-15T10:00", arrival_time="2027-01-15T14:00", duration_minutes=610,
    )
    assert computed.duration_minutes == 600
    assert explicit.duration_minutes == 610


def test_mock_flights_have_the_same_duration_in_both_directions() -> None:
    out = mock_flight_options(origin="TIA", destination="JFK", travel_date="2027-01-15")
    back = mock_flight_options(origin="JFK", destination="TIA", travel_date="2027-01-15")
    assert {option.duration_minutes for option in out} == {option.duration_minutes for option in back}
    assert all(option.duration_minutes and option.duration_minutes > 0 for option in out + back)


def test_same_zone_mock_times_are_unchanged() -> None:
    first = mock_flight_options(origin="TIA", destination="FRA", travel_date="2027-01-15")[0]
    assert (first.departure_time, first.arrival_time, first.duration_minutes) == (
        "2027-01-15T06:30",
        "2027-01-15T08:45",
        135,
    )
