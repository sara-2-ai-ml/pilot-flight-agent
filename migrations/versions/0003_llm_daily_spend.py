"""Claude spend per UTC day, for the daily cap of the public demo.

Revision ID: 0003_llm_daily_spend
Revises: 0002_user_preferences
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_llm_daily_spend"
down_revision: str | None = "0002_user_preferences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_daily_spend",
        sa.Column("day", sa.Text(), primary_key=True),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("llm_daily_spend")
