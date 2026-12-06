"""PostgreSQL engine and schema setup (Alembic migrations run on first use)."""

from __future__ import annotations

import threading

from sqlalchemy import Engine, create_engine

_engines: dict[str, Engine] = {}
_ready: set[str] = set()
_lock = threading.Lock()


class DatabaseNotConfiguredError(RuntimeError):
    """Raised when DATABASE_URL is missing or is not a PostgreSQL URL."""


def normalize_url(url: str) -> str:
    """Cloud providers hand out ``postgres://``; use the psycopg 3 driver explicitly."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def require_database_url(url: str | None) -> str:
    if not url or not url.strip():
        raise DatabaseNotConfiguredError(
            "DATABASE_URL is not set. Pilot stores everything in PostgreSQL: create a free "
            "database at https://neon.tech (or run `docker compose up`) and put its URL in .env.",
        )
    normalized = normalize_url(url.strip())
    if not normalized.startswith("postgresql+psycopg://"):
        raise DatabaseNotConfiguredError("DATABASE_URL must be a PostgreSQL URL (postgresql://...).")
    return normalized


def get_engine(url: str) -> Engine:
    """One pooled engine per database; migrations are applied on first use."""
    resolved = require_database_url(url)
    with _lock:
        engine = _engines.get(resolved)
        if engine is None:
            # pool_pre_ping: serverless Postgres (Neon) closes idle connections; reconnect quietly.
            engine = create_engine(resolved, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_recycle=300)
            _engines[resolved] = engine
        if resolved not in _ready:
            from app.db.migrate import upgrade_to_head

            upgrade_to_head(engine)
            _ready.add(resolved)
    return engine


def dispose_all() -> None:
    """Close pooled connections (tests and shutdown)."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
        _ready.clear()
