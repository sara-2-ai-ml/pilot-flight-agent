"""Initial schema: conversations, login, bookings and the booking audit trail.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation_states",
        sa.Column("conversation_id", sa.Text(), primary_key=True),
        sa.Column("state_json", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
    )
    op.create_index("idx_conversation_states_user", "conversation_states", ["user_id", "updated_at"])

    op.create_table(
        "users",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("uq_users_username_lower", "users", [sa.text("lower(username)")], unique=True)

    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=False),
    )
    op.create_index("idx_auth_sessions_user", "auth_sessions", ["user_id"])

    op.create_table(
        "bookings",
        sa.Column("booking_id", sa.Text(), primary_key=True),
        sa.Column("conversation_id", sa.Text(), nullable=False),
        sa.Column("flight_id", sa.Text(), nullable=False),
        sa.Column("passenger", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
    )
    op.create_index(
        "idx_bookings_idempotency_key",
        "bookings",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index("idx_bookings_conversation_id", "bookings", ["conversation_id"])

    op.create_table(
        "booking_audit",
        sa.Column("audit_id", sa.Text(), primary_key=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("booking_id", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Text(), nullable=True),
        sa.Column("flight_id", sa.Text(), nullable=True),
        sa.Column("passenger", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=True),
        sa.Column("performed_at", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
    )
    op.create_index("idx_booking_audit_booking_id", "booking_audit", ["booking_id"])
    op.create_index("idx_booking_audit_conversation_id", "booking_audit", ["conversation_id"])


def downgrade() -> None:
    op.drop_table("booking_audit")
    op.drop_table("bookings")
    op.drop_table("auth_sessions")
    op.drop_table("users")
    op.drop_table("conversation_states")
