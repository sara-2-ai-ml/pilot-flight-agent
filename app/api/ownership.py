"""Conversation ownership — a signed-in user can only reach their own conversations.

Every endpoint that takes a ``conversation_id`` goes through ``authorize_conversation``.
Someone else's id answers exactly like an id that does not exist (404), so ids cannot
be probed.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from app.agent.state import AgentState, get_state_store
from app.auth.store import AuthUser

NOT_FOUND = "Conversation not found."


def _login_enabled(request: Request) -> bool:
    return bool(request.app.state.settings.auth_enabled)


def authorize_conversation(
    request: Request,
    user: AuthUser,
    conversation_id: str | None,
    *,
    allow_new: bool = False,
) -> AgentState | None:
    """Return the user's conversation state; None for a new id when ``allow_new``."""
    if conversation_id is None:
        if allow_new:
            return None
        raise HTTPException(status_code=404, detail=NOT_FOUND)

    store = get_state_store()
    state = store.get(conversation_id)
    if state is None:
        if allow_new:
            return None
        raise HTTPException(status_code=404, detail=NOT_FOUND)

    if not _login_enabled(request):
        return state

    if store.get_owner(conversation_id) != user.id:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return state


def claim_conversation(user: AuthUser, conversation_id: str) -> None:
    """Record the owner of a conversation the user just created."""
    get_state_store().claim(conversation_id, user.id)
