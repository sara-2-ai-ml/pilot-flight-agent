"""Airport time zones: flight times are local to each airport, durations are not.

A Tirana → New York flight that leaves at 10:00 (Tirana time) and takes 10 hours lands
at 14:00 New York time, not 20:00. Everything that turns local schedule times into a
duration, or a block time into a local arrival, goes through this module.

``tzdata`` (in requirements.txt) provides the zone database on Windows and slim images.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# IATA code → IANA zone for the airports Pilot knows and common hubs. Unknown airports
# simply get no computed duration; they never raise.
AIRPORT_TIMEZONES: dict[str, str] = {
    # Albania & Balkans
    "TIA": "Europe/Tirane",
    "PRN": "Europe/Belgrade",
    "SKP": "Europe/Skopje",
    "BEG": "Europe/Belgrade",
    "TGD": "Europe/Podgorica",
    "ZAG": "Europe/Zagreb",
    "SOF": "Europe/Sofia",
    "OTP": "Europe/Bucharest",
    # Western & Central Europe
    "FRA": "Europe/Berlin",
    "MUC": "Europe/Berlin",
    "BER": "Europe/Berlin",
    "DUS": "Europe/Berlin",
    "HAM": "Europe/Berlin",
    "VIE": "Europe/Vienna",
    "ZRH": "Europe/Zurich",
    "GVA": "Europe/Zurich",
    "CDG": "Europe/Paris",
    "ORY": "Europe/Paris",
    "BRU": "Europe/Brussels",
    "AMS": "Europe/Amsterdam",
    "FCO": "Europe/Rome",
    "MXP": "Europe/Rome",
    "BLQ": "Europe/Rome",
    "BRI": "Europe/Rome",
    "MAD": "Europe/Madrid",
    "BCN": "Europe/Madrid",
    "LIS": "Europe/Lisbon",
    "LHR": "Europe/London",
    "LGW": "Europe/London",
    "STN": "Europe/London",
    "DUB": "Europe/Dublin",
    "CPH": "Europe/Copenhagen",
    "ARN": "Europe/Stockholm",
    "OSL": "Europe/Oslo",
    "HEL": "Europe/Helsinki",
    "WAW": "Europe/Warsaw",
    "PRG": "Europe/Prague",
    "BUD": "Europe/Budapest",
    "ATH": "Europe/Athens",
    "IST": "Europe/Istanbul",
    # Further afield
    "DXB": "Asia/Dubai",
    "DOH": "Asia/Qatar",
    "JFK": "America/New_York",
    "EWR": "America/New_York",
    "BOS": "America/New_York",
    "ORD": "America/Chicago",
    "LAX": "America/Los_Angeles",
    "SFO": "America/Los_Angeles",
    "YYZ": "America/Toronto",
}

_LOCAL_FORMATS = ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")


@lru_cache(maxsize=64)
def airport_zone(code: str | None) -> ZoneInfo | None:
    upper = (code or "").upper()
    name = AIRPORT_TIMEZONES.get(upper)
    if not name:
        from app.core.europe_airports import EUROPE_AIRPORTS  # every covered airport has a zone

        found = EUROPE_AIRPORTS.get(upper)
        name = found.tz if found else None
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:  # pragma: no cover - only without tzdata
        return None


def _parse_local(value: str) -> datetime | None:
    text = (value or "").strip()[:19]
    for fmt in _LOCAL_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def local_arrival(departure_local: datetime, *, origin: str, destination: str, block_minutes: int) -> datetime:
    """Local arrival time at ``destination`` for a departure in ``origin`` local time.

    Falls back to plain addition when either zone is unknown.
    """
    from_zone, to_zone = airport_zone(origin), airport_zone(destination)
    if from_zone is None or to_zone is None:
        return departure_local + timedelta(minutes=block_minutes)
    arrival = departure_local.replace(tzinfo=from_zone) + timedelta(minutes=block_minutes)
    return arrival.astimezone(to_zone).replace(tzinfo=None)


def flight_duration_minutes(
    *,
    origin: str,
    destination: str,
    departure_time: str,
    arrival_time: str,
) -> int | None:
    """Real flying time between two local schedule times, or None when unknowable."""
    from_zone, to_zone = airport_zone(origin), airport_zone(destination)
    departure, arrival = _parse_local(departure_time), _parse_local(arrival_time)
    if from_zone is None or to_zone is None or departure is None or arrival is None:
        return None
    minutes = int(
        (arrival.replace(tzinfo=to_zone) - departure.replace(tzinfo=from_zone)).total_seconds() // 60
    )
    # A negative or day-plus value means the data is inconsistent; don't show it.
    return minutes if 0 < minutes < 24 * 60 else None
