"""Database layer: PostgreSQL, one schema, migrations, atomic writes."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.agent.state import AgentState, PostgresStateStore
from app.config import Settings, get_settings
from app.db import DatabaseNotConfiguredError, get_engine, normalize_url, require_database_url
from app.db.schema import metadata
from app.models.booking import BookingRecord, BookingStatus
from app.tools.booking_store import BookingStore, BookingStoreError


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgres://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("postgresql://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
        ("postgresql+psycopg://u@host/db", "postgresql+psycopg://u@host/db"),
    ],
)
def test_cloud_urls_use_the_psycopg3_driver(url: str, expected: str) -> None:
    assert normalize_url(url) == expected


@pytest.mark.parametrize("url", [None, "", "   ", "sqlite:///data/x.db", "mysql://u@h/db"])
def test_only_postgres_is_accepted(url) -> None:
    with pytest.raises(DatabaseNotConfiguredError):
        require_database_url(url)


def test_missing_database_url_explains_how_to_fix_it() -> None:
    with pytest.raises(DatabaseNotConfiguredError, match="neon.tech"):
        Settings(database_url=None).database


def _record(booking_id: str = "BK-1", key: str | None = "key-1") -> BookingRecord:
    return BookingRecord(
        booking_id=booking_id,
        conversation_id="conv-db",
        flight_id="LH001",
        passenger="Ana Krasniqi",
        status=BookingStatus.PENDING,
        created_at=BookingStore.utc_now_iso(),
        idempotency_key=key,
    )


def test_booking_and_its_audit_entry_commit_together(monkeypatch) -> None:
    store = BookingStore()

    def broken_audit(*_args, **_kwargs):
        raise RuntimeError("audit storage unavailable")

    monkeypatch.setattr(store, "_append_audit", broken_audit)
    with pytest.raises(RuntimeError):
        store.create(_record())
    # The audit failed, so the booking was rolled back too.
    assert store.get("BK-1") is None

    monkeypatch.undo()
    store.create(_record())
    assert store.get("BK-1") is not None
    assert [entry.action.value for entry in store.list_audit(booking_id="BK-1")] == ["create"]


def test_duplicate_booking_ids_are_rejected() -> None:
    store = BookingStore()
    store.create(_record())
    with pytest.raises(BookingStoreError):
        store.create(_record(key="key-2"))
    assert len(store.list_audit(booking_id="BK-1")) == 1


def test_state_round_trips_with_ownership() -> None:
    store = PostgresStateStore()
    state = AgentState.new(conversation_id="conv-db", trace_id="t")
    state.record_message("user", "Find flights to Frankfurt — çfarë ka?")
    store.save(state)
    assert store.claim("conv-db", "user-1") is True
    assert store.claim("conv-db", "user-2") is False
    restored = store.get("conv-db")
    assert restored is not None and restored.transcript[0].text.endswith("çfarë ka?")
    assert [item.state.conversation_id for item in store.list_for_user("user-1")] == ["conv-db"]


def test_agent_state_is_queryable_jsonb() -> None:
    store = PostgresStateStore()
    state = AgentState.new(conversation_id="conv-json", trace_id="t")
    state.flight_search.origin = "TIA"
    store.save(state)
    with get_engine(get_settings().database).connect() as connection:
        data_type = connection.execute(
            text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name = 'conversation_states' AND column_name = 'state_json'",
            ),
        ).scalar_one()
        origin = connection.execute(
            text("SELECT state_json->'flight_search'->>'origin' FROM conversation_states WHERE conversation_id = 'conv-json'"),
        ).scalar_one()
    assert (data_type, origin) == ("jsonb", "TIA")


def test_migrations_build_exactly_the_schema_in_code() -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    with get_engine(get_settings().database).connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, metadata) == []
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == "0002_user_preferences"
