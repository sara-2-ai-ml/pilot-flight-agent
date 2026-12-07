"""The single source of truth for Pilot's tables (Alembic migrations are generated from it).

Agent state is JSONB, so it can be indexed and queried with SQL. Timestamps are
ISO-8601 UTC strings, which sort correctly as text.
"""

from __future__ import annotations

from sqlalchemy import Column, Float, Index, Integer, MetaData, Table, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

# -- conversations ------------------------------------------------------------

conversation_states = Table(
    "conversation_states",
    metadata,
    Column("conversation_id", Text, primary_key=True),
    Column("state_json", JSONB, nullable=False),
    Column("updated_at", Text, nullable=False),
    Column("user_id", Text, nullable=True),  # None = not claimed (pre-login data)
    Index("idx_conversation_states_user", "user_id", "updated_at"),
)

# -- login --------------------------------------------------------------------

users = Table(
    "users",
    metadata,
    Column("user_id", Text, primary_key=True),
    Column("username", Text, nullable=False),
    Column("password_hash", Text, nullable=False),  # scrypt, never the password
    Column("created_at", Text, nullable=False),
)
# Usernames are unique regardless of case ("Sara" == "sara").
Index("uq_users_username_lower", func.lower(users.c.username), unique=True)

auth_sessions = Table(
    "auth_sessions",
    metadata,
    Column("token_hash", Text, primary_key=True),  # sha256 of the cookie, never the cookie
    Column("user_id", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    Column("expires_at", Text, nullable=False),
    Index("idx_auth_sessions_user", "user_id"),
)

# -- bookings -----------------------------------------------------------------

bookings = Table(
    "bookings",
    metadata,
    Column("booking_id", Text, primary_key=True),
    Column("conversation_id", Text, nullable=False),
    Column("flight_id", Text, nullable=False),
    Column("passenger", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    Column("idempotency_key", Text, nullable=True),
    Index(
        "idx_bookings_idempotency_key",
        "idempotency_key",
        unique=True,
        postgresql_where=text("idempotency_key IS NOT NULL"),
    ),
    Index("idx_bookings_conversation_id", "conversation_id"),
)

booking_audit = Table(
    "booking_audit",
    metadata,
    Column("audit_id", Text, primary_key=True),
    Column("action", Text, nullable=False),
    Column("booking_id", Text, nullable=False),
    Column("conversation_id", Text, nullable=True),
    Column("flight_id", Text, nullable=True),
    Column("passenger", Text, nullable=True),
    Column("actor", Text, nullable=False),
    Column("trace_id", Text, nullable=True),
    Column("performed_at", Text, nullable=False),
    Column("detail", Text, nullable=True),
    Index("idx_booking_audit_booking_id", "booking_id"),
    Index("idx_booking_audit_conversation_id", "conversation_id"),
)

# -- what Pilot remembers about a user ------------------------------------------

user_preferences = Table(
    "user_preferences",
    metadata,
    Column("user_id", Text, primary_key=True),
    Column("prefs", JSONB, nullable=False),  # {"origins": {"TIA": 3}, "searches": 4}
    Column("updated_at", Text, nullable=False),
)

# -- Claude spend per day (daily cap for the public demo) ------------------------

llm_daily_spend = Table(
    "llm_daily_spend",
    metadata,
    Column("day", Text, primary_key=True),  # UTC date, "2026-12-07"
    Column("cost_usd", Float, nullable=False),
    Column("calls", Integer, nullable=False),
    Column("updated_at", Text, nullable=False),
)
