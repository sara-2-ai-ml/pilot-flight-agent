"""Run Alembic migrations from code (used on startup when DATABASE_URL points at Postgres)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def alembic_config(url: str):
    from alembic.config import Config

    config = Config(str(_PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_PROJECT_ROOT / "migrations"))
    # Alembic's config parser treats "%" as interpolation; escape it in passwords.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def upgrade_to_head(engine: Engine) -> None:
    from alembic import command

    config = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
