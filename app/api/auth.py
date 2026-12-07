"""Login endpoints — POST /auth/login, POST /auth/logout, GET /auth/me.

The session lives in an HttpOnly cookie, so the frontend never touches the token
and a script injected into the page cannot read it.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth.store import AuthStore, AuthUser
from app.auth.throttle import LoginThrottle
from app.config import Settings
from app.core.logging import get_logger

router = APIRouter(prefix="/auth", tags=["auth"])
logger = get_logger("api.auth")

LOCAL_USER = AuthUser(id="local", username="local")
"""Owner used when login is turned off (AUTH_ENABLED=false), e.g. in tests."""


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=512)


class MeResponse(BaseModel):
    username: str
    auth_enabled: bool = True


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _auth_store(request: Request) -> AuthStore:
    return request.app.state.auth_store


def _throttle(request: Request) -> LoginThrottle:
    return request.app.state.login_throttle


def current_user(request: Request) -> AuthUser:
    """FastAPI dependency: the signed-in user, or 401."""
    settings = _settings(request)
    if not settings.auth_enabled:
        return LOCAL_USER
    token = request.cookies.get(settings.auth_cookie_name)
    user = _auth_store(request).user_for_session(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    return user


def _client_key(request: Request, username: str) -> str:
    # Same client IP as the rate limiter: behind a proxy (Vercel), the socket address is
    # the proxy's, which would lock every visitor out together after a few bad passwords.
    from app.core.middleware import client_ip_from_request

    return f"{client_ip_from_request(request)}|{username.strip().lower()}"


@router.post("/login", response_model=MeResponse)
def login(body: LoginRequest, request: Request, response: Response) -> MeResponse:
    settings = _settings(request)
    if not settings.auth_enabled:
        return MeResponse(username=LOCAL_USER.username, auth_enabled=False)

    throttle = _throttle(request)
    key = _client_key(request, body.username)
    wait = throttle.retry_after(key)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Please wait a few minutes and try again.",
            headers={"Retry-After": str(wait)},
        )

    user = _auth_store(request).authenticate(body.username, body.password)
    if user is None:
        throttle.record_failure(key)
        logger.info("login_failed", extra={"event": "login_failed"})
        raise HTTPException(status_code=401, detail="Wrong username or password.")

    throttle.reset(key)
    ttl = timedelta(hours=settings.auth_session_ttl_hours)
    token = _auth_store(request).create_session(user, ttl=ttl)
    response.set_cookie(
        settings.auth_cookie_name,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,  # type: ignore[arg-type]
        path="/",
    )
    logger.info("login_succeeded", extra={"event": "login_succeeded", "user_id": user.id})
    return MeResponse(username=user.username)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> Response:
    settings = _settings(request)
    _auth_store(request).delete_session(request.cookies.get(settings.auth_cookie_name))
    response.delete_cookie(settings.auth_cookie_name, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=MeResponse)
def me(request: Request, user: AuthUser = Depends(current_user)) -> MeResponse:
    return MeResponse(username=user.username, auth_enabled=_settings(request).auth_enabled)
