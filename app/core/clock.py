"""Single source of "today" for the app.

Date logic (past-date checks, default search dates, year inference) reads the
date from here instead of calling ``date.today()`` directly, so tests and evals
can pin a fixed day and never start failing as the calendar moves on.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

_frozen_today: date | None = None


def today() -> date:
    """Return the current date, or the pinned date while one is set."""
    return _frozen_today or date.today()


def freeze_today(value: date | None) -> None:
    """Pin ``today()`` to ``value`` (``None`` restores the real calendar)."""
    global _frozen_today
    _frozen_today = value


@contextmanager
def frozen_today(value: date) -> Iterator[date]:
    """Temporarily pin ``today()`` inside a ``with`` block."""
    previous = _frozen_today
    freeze_today(value)
    try:
        yield value
    finally:
        freeze_today(previous)
