"""Users and login sessions, stored in PostgreSQL next to the conversations."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select

from app.auth.passwords import DUMMY_HASH, hash_password, verify_password
from app.db import get_engine
from app.db.schema import auth_sessions, users


@dataclass(frozen=True)
class AuthUser:
    id: str
    username: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_digest(token: str) -> str:
    # Only a hash of the session token is stored: a leaked database cannot be
    # replayed as a cookie.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthStore:
    def __init__(self, database_url: str) -> None:
        self._engine = get_engine(database_url)

    def _find(self, connection, username: str):
        return connection.execute(
            select(users.c.user_id, users.c.username, users.c.password_hash).where(
                func.lower(users.c.username) == username.strip().lower(),
            ),
        ).first()

    # -- users -------------------------------------------------------------

    def ensure_user(self, username: str, password: str) -> AuthUser:
        """Create the account, or update its password if it changed in the config."""
        username = username.strip()
        with self._engine.begin() as connection:
            row = self._find(connection, username)
            if row is None:
                user = AuthUser(id=uuid4().hex, username=username)
                connection.execute(
                    users.insert().values(
                        user_id=user.id,
                        username=username,
                        password_hash=hash_password(password),
                        created_at=_now().isoformat(),
                    ),
                )
                return user
            user = AuthUser(id=row.user_id, username=row.username)
            if not verify_password(password, row.password_hash):
                connection.execute(
                    users.update().where(users.c.user_id == user.id).values(password_hash=hash_password(password)),
                )
                # A new password signs everybody out of the old one.
                connection.execute(auth_sessions.delete().where(auth_sessions.c.user_id == user.id))
            return user

    def authenticate(self, username: str, password: str) -> AuthUser | None:
        with self._engine.connect() as connection:
            row = self._find(connection, username)
        if row is None:
            verify_password(password, DUMMY_HASH)
            return None
        if not verify_password(password, row.password_hash):
            return None
        return AuthUser(id=row.user_id, username=row.username)

    # -- sessions ----------------------------------------------------------

    def create_session(self, user: AuthUser, *, ttl: timedelta) -> str:
        token = secrets.token_urlsafe(32)
        now = _now()
        with self._engine.begin() as connection:
            connection.execute(auth_sessions.delete().where(auth_sessions.c.expires_at < now.isoformat()))
            connection.execute(
                auth_sessions.insert().values(
                    token_hash=_token_digest(token),
                    user_id=user.id,
                    created_at=now.isoformat(),
                    expires_at=(now + ttl).isoformat(),
                ),
            )
        return token

    def user_for_session(self, token: str | None) -> AuthUser | None:
        if not token:
            return None
        with self._engine.connect() as connection:
            row = connection.execute(
                select(users.c.user_id, users.c.username, auth_sessions.c.expires_at)
                .select_from(auth_sessions.join(users, users.c.user_id == auth_sessions.c.user_id))
                .where(auth_sessions.c.token_hash == _token_digest(token)),
            ).first()
        if row is None or row.expires_at < _now().isoformat():
            return None
        return AuthUser(id=row.user_id, username=row.username)

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._engine.begin() as connection:
            connection.execute(auth_sessions.delete().where(auth_sessions.c.token_hash == _token_digest(token)))
