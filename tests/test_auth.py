"""Login: one demo account from the env, HttpOnly session cookie, brute-force limit."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.passwords import hash_password, verify_password
from app.auth.store import AuthStore
from app.config import Settings, get_settings
from app.main import create_app
from tests.db_helpers import column_values

USERNAME = "demo"
PASSWORD = "correct horse battery staple"


def _settings(**overrides) -> Settings:
    values = {
        "auth_enabled": True,
        "auth_username": USERNAME,
        "auth_password": PASSWORD,
        "rate_limit_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(_settings()))


def _login(client: TestClient, username: str = USERNAME, password: str = PASSWORD):
    return client.post("/auth/login", json={"username": username, "password": password})


# -- protected endpoints ------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/auth/me", None),
        ("post", "/chat", {"message": "Find flights TIA to FRA"}),
        ("get", "/conversations", None),
        ("get", "/conversations/abc", None),
        ("delete", "/conversations/abc", None),
        ("get", "/trips", None),
        ("get", "/approvals/pending?conversation_id=abc", None),
        ("post", "/approvals/confirm", {"conversation_id": "abc"}),
        ("post", "/approvals/cancel", {"conversation_id": "abc"}),
        (
            "post",
            "/checkout/complete",
            {
                "conversation_id": "abc",
                "cardholder_name": "A",
                "card_number": "4242424242424242",
                "expiry": "12/30",
                "cvc": "123",
            },
        ),
    ],
)
def test_everything_but_health_needs_a_session(client: TestClient, method: str, path: str, body) -> None:
    response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
    assert response.status_code == 401


def test_health_stays_public(client: TestClient) -> None:
    assert client.get("/health").status_code == 200


# -- login / logout -----------------------------------------------------------


def test_login_sets_an_httponly_cookie_and_me_works(client: TestClient) -> None:
    response = _login(client)
    assert response.status_code == 200
    assert response.json()["username"] == USERNAME
    cookie_header = response.headers["set-cookie"].lower()
    assert "pilot_session=" in cookie_header
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header

    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json() == {"username": USERNAME, "auth_enabled": True}


def test_username_is_case_insensitive(client: TestClient) -> None:
    assert _login(client, username="DEMO").status_code == 200


@pytest.mark.parametrize(("username", "password"), [(USERNAME, "wrong"), ("nobody", PASSWORD)])
def test_wrong_credentials_get_the_same_answer(client: TestClient, username: str, password: str) -> None:
    response = _login(client, username, password)
    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong username or password."
    assert "set-cookie" not in response.headers


def test_logout_ends_the_session(client: TestClient) -> None:
    _login(client)
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_a_forged_cookie_is_rejected(client: TestClient) -> None:
    client.cookies.set("pilot_session", "not-a-real-token")
    assert client.get("/auth/me").status_code == 401


def test_repeated_wrong_passwords_are_slowed_down(client: TestClient) -> None:
    for _ in range(5):
        assert _login(client, password="guess").status_code == 401
    blocked = _login(client)  # even the right password waits now
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0


def test_nobody_can_sign_in_when_no_account_is_configured() -> None:
    client = TestClient(create_app(_settings(auth_username=None, auth_password=None)))
    assert _login(client).status_code == 401


# -- what is stored -----------------------------------------------------------


def test_database_keeps_no_plain_password_or_session_token(client: TestClient) -> None:
    token = _login(client).cookies.get("pilot_session")
    assert token
    password_hashes = column_values("users", "password_hash")
    session_rows = column_values("auth_sessions", "token_hash")
    assert password_hashes and all(PASSWORD not in value for value in password_hashes)
    assert all(value.startswith("scrypt$") for value in password_hashes)
    assert session_rows and token not in session_rows


def test_changing_the_password_signs_everyone_out(client: TestClient) -> None:
    _login(client)
    assert client.get("/auth/me").status_code == 200

    TestClient(create_app(_settings(auth_password="a brand new password")))  # restart with new config
    assert client.get("/auth/me").status_code == 401
    assert _login(client).status_code == 401
    assert _login(client, password="a brand new password").status_code == 200


def test_expired_sessions_are_rejected(tmp_path) -> None:
    store = AuthStore(get_settings().database)
    user = store.ensure_user("demo", "pw")
    token = store.create_session(user, ttl=timedelta(seconds=-1))
    assert store.user_for_session(token) is None
    assert store.user_for_session(store.create_session(user, ttl=timedelta(hours=1))) == user


def test_password_hashing_round_trip() -> None:
    encoded = hash_password("s3cret")
    assert encoded != hash_password("s3cret")  # salted
    assert verify_password("s3cret", encoded)
    assert not verify_password("S3cret", encoded)
    assert not verify_password("s3cret", "garbage")
