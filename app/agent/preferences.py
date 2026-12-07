"""What Pilot remembers about a user across conversations.

Only travel habits Pilot can act on, learned from the user's own searches — today the
usual departure airport. Nothing is inferred about the person, no traveler names are
kept, and the user can see and wipe it (GET/DELETE /me/preferences).

"Usual" means: searched from it at least ``HOME_MIN_SEARCHES`` times, and more often
than from anywhere else. Pilot then *asks* ("Usually from Tirana — use it again?")
instead of filling it in silently.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

HOME_MIN_SEARCHES = 2


@dataclass
class UserPreferences:
    origins: dict[str, int] = field(default_factory=dict)  # airport code → searches from it
    searches: int = 0

    @property
    def home_airport(self) -> str | None:
        if not self.origins:
            return None
        ranked = sorted(self.origins.items(), key=lambda item: item[1], reverse=True)
        code, count = ranked[0]
        if count < HOME_MIN_SEARCHES or (len(ranked) > 1 and ranked[1][1] == count):
            return None  # not enough evidence, or a tie: don't guess
        return code

    def to_json(self) -> dict[str, object]:
        return {"origins": dict(self.origins), "searches": self.searches}

    @classmethod
    def from_json(cls, value: object) -> UserPreferences:
        data = value if isinstance(value, dict) else {}
        origins = data.get("origins") if isinstance(data.get("origins"), dict) else {}
        return cls(
            origins={str(code).upper(): int(count) for code, count in origins.items() if isinstance(count, int)},
            searches=int(data.get("searches") or 0),
        )


class PreferenceStore:
    """Per-user preferences in PostgreSQL (table ``user_preferences``)."""

    def __init__(self, database_url: str | None = None) -> None:
        from app.db import get_engine

        if database_url is None:
            from app.config import get_settings

            database_url = get_settings().database
        self._engine = get_engine(database_url)

    def get(self, user_id: str) -> UserPreferences:
        from sqlalchemy import select

        from app.db.schema import user_preferences

        with self._engine.connect() as connection:
            row = connection.execute(
                select(user_preferences.c.prefs).where(user_preferences.c.user_id == user_id)
            ).first()
        return UserPreferences.from_json(row[0]) if row else UserPreferences()

    def record_search(self, user_id: str, *, origin: str | None) -> UserPreferences:
        """Count one flight search from ``origin`` (read-modify-write under a row lock)."""
        from sqlalchemy import select

        from app.db.schema import user_preferences
        from app.db.upsert import upsert

        with self._engine.begin() as connection:
            row = connection.execute(
                select(user_preferences.c.prefs).where(user_preferences.c.user_id == user_id).with_for_update()
            ).first()
            prefs = UserPreferences.from_json(row[0]) if row else UserPreferences()
            prefs.searches += 1
            if origin:
                code = origin.upper()
                prefs.origins[code] = prefs.origins.get(code, 0) + 1
            upsert(
                connection,
                user_preferences,
                {
                    "user_id": user_id,
                    "prefs": prefs.to_json(),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                key="user_id",
                update=("prefs", "updated_at"),
            )
        return prefs

    def forget(self, user_id: str) -> None:
        from app.db.schema import user_preferences

        with self._engine.begin() as connection:
            connection.execute(user_preferences.delete().where(user_preferences.c.user_id == user_id))


_store: PreferenceStore | None = None


def get_preference_store() -> PreferenceStore:
    global _store
    if _store is None:
        _store = PreferenceStore()
    return _store


def reset_preference_store() -> None:
    global _store
    _store = None
