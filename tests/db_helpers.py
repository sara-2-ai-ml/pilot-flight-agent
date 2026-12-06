"""Read tables in tests."""

from __future__ import annotations

from sqlalchemy import func, select

from app.config import get_settings
from app.db import get_engine
from app.db.schema import metadata


def row_count(table: str = "bookings") -> int:
    with get_engine(get_settings().database).connect() as connection:
        return int(connection.execute(select(func.count()).select_from(metadata.tables[table])).scalar_one())


def column_values(table: str, column: str) -> list[object]:
    model = metadata.tables[table]
    with get_engine(get_settings().database).connect() as connection:
        return list(connection.execute(select(model.c[column])).scalars())
