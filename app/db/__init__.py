"""Database layer: PostgreSQL for everything (conversations, login, bookings).

Set ``DATABASE_URL`` (e.g. a free Neon database). The schema lives in app/db/schema.py
and is applied with Alembic migrations, automatically on startup.
"""

from app.db.engine import DatabaseNotConfiguredError, get_engine, normalize_url, require_database_url
from app.db.schema import metadata

__all__ = ["DatabaseNotConfiguredError", "get_engine", "metadata", "normalize_url", "require_database_url"]
