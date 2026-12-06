"""INSERT ... ON CONFLICT DO UPDATE (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from sqlalchemy import Connection, Table
from sqlalchemy.dialects.postgresql import insert


def upsert(
    connection: Connection,
    table: Table,
    values: Mapping[str, object],
    *,
    key: str,
    update: Iterable[str],
) -> None:
    statement = insert(table).values(**values)
    statement = statement.on_conflict_do_update(
        index_elements=[table.c[key]],
        set_={column: statement.excluded[column] for column in update},
    )
    connection.execute(statement)
