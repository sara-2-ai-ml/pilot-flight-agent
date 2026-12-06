"""Centralized AgentState — single source of truth for agent sessions."""

import sqlite3
import re
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from app.models.agent import Language, ReflectionRecord, ToolCallRecord
from app.models.booking import BookingState
from app.models.flight import FlightSearchState
from app.models.planning import Plan


class AgentState(BaseModel):
    """Full session state for one conversation."""

    conversation_id: str
    trace_id: str
    user_message: str = ""
    language: Language = Language.UNKNOWN
    user_context: dict[str, str] = Field(default_factory=dict)
    current_intent: str | None = None
    plan: Plan = Field(default_factory=Plan)
    flight_search: FlightSearchState = Field(default_factory=FlightSearchState)
    booking: BookingState = Field(default_factory=BookingState)
    tool_history: list[ToolCallRecord] = Field(default_factory=list)
    reflection_history: list[ReflectionRecord] = Field(default_factory=list)
    pending_approval: dict[str, object] | None = None
    iteration_count: int = 0
    llm_call_count: int = 0
    token_usage: int = 0
    step_retry_counts: dict[str, int] = Field(default_factory=dict)
    replan_count: int = 0
    pending_question: str | None = None

    @classmethod
    def new(cls, *, conversation_id: str, trace_id: str) -> "AgentState":
        return cls(conversation_id=conversation_id, trace_id=trace_id)


class StateStore(Protocol):
    def get(self, conversation_id: str) -> AgentState | None: ...

    def save(self, state: AgentState) -> None: ...

    def clear(self) -> None: ...


class InMemoryStateStore:
    """Session store for development and tests."""

    def __init__(self) -> None:
        self._sessions: dict[str, AgentState] = {}

    def get(self, conversation_id: str) -> AgentState | None:
        stored = self._sessions.get(conversation_id)
        if stored is None:
            return None
        return stored.model_copy(deep=True)

    def save(self, state: AgentState) -> None:
        self._sessions[state.conversation_id] = state.model_copy(deep=True)

    def clear(self) -> None:
        self._sessions.clear()


class SQLiteStateStore:
    """Persistent conversation state shared by processes using one SQLite file."""

    def __init__(self, db_path: str, *, busy_timeout_ms: int = 5_000) -> None:
        self.db_path = db_path
        self.busy_timeout_ms = busy_timeout_ms
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.db_path,
            timeout=self.busy_timeout_ms / 1_000,
        )
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_states (
                    conversation_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """,
            )

    def get(self, conversation_id: str) -> AgentState | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT state_json FROM conversation_states WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return AgentState.model_validate_json(row[0])

    def save(self, state: AgentState) -> None:
        payload = state.model_dump_json()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO conversation_states (conversation_id, state_json)
                VALUES (?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    state_json = excluded.state_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (state.conversation_id, payload),
            )

    def clear(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM conversation_states")


_default_store: StateStore | None = None
_default_store_path: str | None = None


def configure_state_store(db_path: str) -> StateStore:
    """Configure and return the process-default persistent state store."""
    global _default_store, _default_store_path
    resolved_path = str(Path(db_path))
    if _default_store is None or _default_store_path != resolved_path:
        _default_store = SQLiteStateStore(resolved_path)
        _default_store_path = resolved_path
    return _default_store


def get_state_store() -> StateStore:
    if _default_store is None:
        from app.config import get_settings

        return configure_state_store(get_settings().state_db_path)
    return _default_store


def new_conversation_id() -> str:
    return uuid4().hex


def detect_language(message: str) -> Language:
    """Minimal language hint until intent understanding (Phase 2)."""
    lowered = message.lower()
    albanian_hints = (
        "fluturim",
        "rezervo",
        "nga",
        "per",
        "për",
        "dëshiroj",
        "desha",
        "dua",
        "muaji",
        "tetor",
        "nje",
        "jam ne",
        "dua te",
        "vete",
    )
    if any(hint in lowered for hint in albanian_hints):
        return Language.SQ
    english_hints = ("flight", "book", "from", "want to", "i am in", "i'm in", "travel")
    if any(hint in lowered for hint in english_hints):
        return Language.EN
    return Language.UNKNOWN


def _update_conversation_language(state: AgentState, message: str) -> None:
    """Keep an established language unless the user consistently switches."""
    lowered = message.lower().strip()
    explicit_language: Language | None = None
    if re.search(r"\b(?:fol|flit)\s+(?:shqip|n[eë]\s+shqip)\b", lowered) or re.search(
        r"\bspeak\s+(?:in\s+)?albanian\b",
        lowered,
    ):
        explicit_language = Language.SQ
    elif re.search(r"\b(?:fol|flit)\s+(?:anglisht|n[eë]\s+anglisht)\b", lowered) or re.search(
        r"\bspeak\s+(?:in\s+)?english\b",
        lowered,
    ):
        explicit_language = Language.EN

    if explicit_language is not None:
        state.language = explicit_language
        state.user_context["explicit_language"] = explicit_language.value
        state.user_context.pop("language_switch_candidate", None)
        state.user_context.pop("language_switch_count", None)
        return

    explicit_preference = state.user_context.get("explicit_language")
    if explicit_preference in {Language.EN.value, Language.SQ.value}:
        state.language = Language(explicit_preference)
        return

    detected = detect_language(message)
    if state.language == Language.UNKNOWN:
        state.language = detected if detected != Language.UNKNOWN else Language.EN
        return
    if detected in {Language.UNKNOWN, state.language}:
        state.user_context.pop("language_switch_candidate", None)
        state.user_context.pop("language_switch_count", None)
        return

    candidate = state.user_context.get("language_switch_candidate")
    count = int(state.user_context.get("language_switch_count", "0"))
    count = count + 1 if candidate == detected.value else 1
    if count >= 2:
        state.language = detected
        state.user_context.pop("language_switch_candidate", None)
        state.user_context.pop("language_switch_count", None)
        return
    state.user_context["language_switch_candidate"] = detected.value
    state.user_context["language_switch_count"] = str(count)


def update_from_user_message(
    state: AgentState,
    *,
    user_message: str,
    trace_id: str,
) -> AgentState:
    """Apply the current user turn to session state."""
    state.trace_id = trace_id
    state.user_message = user_message
    _update_conversation_language(state, user_message)
    if state.pending_question is not None:
        state.pending_question = None
    return state


def create_state_for_turn(
    *,
    conversation_id: str,
    trace_id: str,
    user_message: str,
) -> AgentState:
    """Create a new session state from an incoming user message."""
    state = AgentState.new(conversation_id=conversation_id, trace_id=trace_id)
    return update_from_user_message(state, user_message=user_message, trace_id=trace_id)
