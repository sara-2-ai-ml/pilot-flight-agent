"""Daily Claude spend, shared by every instance — the cap that keeps a public demo cheap.

Each Claude call adds its estimated cost (``MODEL_PRICES`` in ``app/core/claude.py``) to
today's row in ``llm_daily_spend``. Before a call, ``create_message`` checks the total
against ``DAILY_LLM_BUDGET_USD``; once it is reached, Pilot answers with its built-in
rules until the next UTC day.

The cap is a soft limit: calls already in flight when it is reached still finish, so the
total can go over by a few cents. If the ledger can't be read, Claude stays available —
a database hiccup should not take the whole demo down.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.core import clock
from app.core.logging import get_logger

logger = get_logger("core.spend")


def _today() -> str:
    return clock.today().isoformat()


class SpendLedger:
    """Claude spend per UTC day, in PostgreSQL (table ``llm_daily_spend``)."""

    def __init__(self, database_url: str) -> None:
        from app.db import get_engine

        self._engine = get_engine(database_url)

    def spent(self, day: str | None = None) -> float:
        from sqlalchemy import select

        from app.db.schema import llm_daily_spend

        with self._engine.connect() as connection:
            value = connection.execute(
                select(llm_daily_spend.c.cost_usd).where(llm_daily_spend.c.day == (day or _today()))
            ).scalar()
        return float(value or 0.0)

    def add(self, cost_usd: float, day: str | None = None) -> None:
        """Add one call's cost to the day's total (atomic, safe across instances)."""
        from sqlalchemy.dialects.postgresql import insert

        from app.db.schema import llm_daily_spend

        statement = insert(llm_daily_spend).values(
            day=day or _today(),
            cost_usd=cost_usd,
            calls=1,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        statement = statement.on_conflict_do_update(
            index_elements=[llm_daily_spend.c.day],
            set_={
                "cost_usd": llm_daily_spend.c.cost_usd + statement.excluded.cost_usd,
                "calls": llm_daily_spend.c.calls + 1,
                "updated_at": statement.excluded.updated_at,
            },
        )
        with self._engine.begin() as connection:
            connection.execute(statement)


_ledgers: dict[str, SpendLedger] = {}


def _ledger(database_url: str) -> SpendLedger:
    if database_url not in _ledgers:
        _ledgers[database_url] = SpendLedger(database_url)
    return _ledgers[database_url]


def budget_reached(settings) -> bool:
    """True when today's Claude spend has reached the daily cap (never True without a cap)."""
    cap = float(getattr(settings, "daily_llm_budget_usd", 0.0) or 0.0)
    if cap <= 0:
        return False
    try:
        return _ledger(settings.database).spent() >= cap
    except Exception:  # noqa: BLE001 - a ledger problem must not block replies
        logger.warning("llm_spend_unreadable", extra={"event": "llm_spend_unreadable"})
        return False


def record_spend(settings, cost_usd: float | None) -> None:
    """Add one call's estimated cost to today's total (only when a cap is set)."""
    if not cost_usd or float(getattr(settings, "daily_llm_budget_usd", 0.0) or 0.0) <= 0:
        return
    try:
        _ledger(settings.database).add(float(cost_usd))
    except Exception:  # noqa: BLE001
        logger.warning("llm_spend_not_recorded", extra={"event": "llm_spend_not_recorded"})
