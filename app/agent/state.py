"""Centralized AgentState — single source of truth for agent sessions."""

import re
from datetime import datetime, timezone
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from app.models.agent import Language, ReflectionRecord, ToolCallRecord
from app.models.booking import BookingState
from app.models.flight import FlightSearchState
from app.models.planning import Plan


MAX_TRANSCRIPT_ENTRIES = 200


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _updated_stamp() -> str:
    # Microseconds, so "newest first" holds even for messages in the same second.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class TranscriptEntry(BaseModel):
    """One visible chat message, kept so a conversation can be reopened later."""

    role: Literal["user", "agent"]
    text: str
    at: str = Field(default_factory=utc_now_iso)
    flight_options: dict[str, object] | None = None


class TripRecord(BaseModel):
    """A confirmed booking, with the flight details the user saw when approving it."""

    booking_id: str
    flight_id: str
    origin: str
    destination: str
    origin_city: str | None = None
    destination_city: str | None = None
    departure_time: str
    arrival_time: str
    passenger: str
    booked_at: str = Field(default_factory=utc_now_iso)
    passengers: list[str] = Field(default_factory=list)
    return_flight_id: str | None = None
    return_booking_id: str | None = None
    return_departure_time: str | None = None
    return_arrival_time: str | None = None
    total_price: float | None = None
    currency: str | None = None
    status: Literal["confirmed", "cancelled"] = "confirmed"
    cancelled_at: str | None = None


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
    llm_cost_usd: float = 0.0  # estimated Claude spend for this conversation
    step_retry_counts: dict[str, int] = Field(default_factory=dict)
    replan_count: int = 0
    pending_question: str | None = None
    transcript: list[TranscriptEntry] = Field(default_factory=list)
    trips: list[TripRecord] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)

    @classmethod
    def new(cls, *, conversation_id: str, trace_id: str) -> "AgentState":
        return cls(conversation_id=conversation_id, trace_id=trace_id)

    def record_message(
        self,
        role: Literal["user", "agent"],
        text: str,
        *,
        flight_options: dict[str, object] | None = None,
    ) -> None:
        """Append a visible chat message (bounded, oldest dropped first)."""
        if not text.strip() and flight_options is None:
            return
        self.transcript.append(TranscriptEntry(role=role, text=text, flight_options=flight_options))
        if len(self.transcript) > MAX_TRANSCRIPT_ENTRIES:
            del self.transcript[: len(self.transcript) - MAX_TRANSCRIPT_ENTRIES]

    def recent_conversation(self, limit: int = 6, *, max_chars: int = 220) -> str:
        """The last few visible messages, for prompts ("" when there are none).

        Lets Claude read a short answer like "toronto" as the answer to the question
        it asked a moment ago. Flight lists are summarized, long texts shortened.
        """
        lines: list[str] = []
        for entry in self.transcript[-limit:]:
            text = " ".join(entry.text.split())
            if entry.flight_options and not text:
                text = "(showed a list of flights)"
            if len(text) > max_chars:
                text = text[: max_chars - 1].rstrip() + "…"
            lines.append(f"{'Customer' if entry.role == 'user' else 'Pilot'}: {text}")
        return "\n".join(lines)


class ConversationSummary(BaseModel):
    """Row of a user's conversation list."""

    state: AgentState
    updated_at: str


class StateStore(Protocol):
    def get(self, conversation_id: str) -> AgentState | None: ...

    def save(self, state: AgentState) -> None: ...

    def clear(self) -> None: ...

    # Ownership — which user a conversation belongs to (None = not claimed yet).
    def get_owner(self, conversation_id: str) -> str | None: ...

    def claim(self, conversation_id: str, user_id: str) -> bool: ...

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[ConversationSummary]: ...

    def delete(self, conversation_id: str) -> None: ...


class InMemoryStateStore:
    """Session store for development and tests."""

    def __init__(self) -> None:
        self._sessions: dict[str, AgentState] = {}
        self._owners: dict[str, str] = {}
        self._updated: dict[str, str] = {}

    def get(self, conversation_id: str) -> AgentState | None:
        stored = self._sessions.get(conversation_id)
        if stored is None:
            return None
        return stored.model_copy(deep=True)

    def save(self, state: AgentState) -> None:
        self._sessions[state.conversation_id] = state.model_copy(deep=True)
        self._updated[state.conversation_id] = _updated_stamp()

    def clear(self) -> None:
        self._sessions.clear()
        self._owners.clear()
        self._updated.clear()

    def get_owner(self, conversation_id: str) -> str | None:
        return self._owners.get(conversation_id)

    def claim(self, conversation_id: str, user_id: str) -> bool:
        if conversation_id not in self._sessions:
            return False
        owner = self._owners.setdefault(conversation_id, user_id)
        return owner == user_id

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[ConversationSummary]:
        owned = [cid for cid, owner in self._owners.items() if owner == user_id and cid in self._sessions]
        owned.sort(key=lambda cid: self._updated.get(cid, ""), reverse=True)
        return [
            ConversationSummary(state=self._sessions[cid].model_copy(deep=True), updated_at=self._updated.get(cid, ""))
            for cid in owned[:limit]
        ]

    def delete(self, conversation_id: str) -> None:
        self._sessions.pop(conversation_id, None)
        self._owners.pop(conversation_id, None)
        self._updated.pop(conversation_id, None)


class PostgresStateStore:
    """Persistent conversation state in PostgreSQL (the agent state is a JSONB document)."""

    def __init__(self, database_url: str | None = None) -> None:
        from app.db import get_engine

        if database_url is None:
            from app.config import get_settings

            database_url = get_settings().database
        self._engine = get_engine(database_url)

    @property
    def _table(self):
        from app.db.schema import conversation_states

        return conversation_states

    def get(self, conversation_id: str) -> AgentState | None:
        from sqlalchemy import select

        with self._engine.connect() as connection:
            row = connection.execute(
                select(self._table.c.state_json).where(self._table.c.conversation_id == conversation_id),
            ).first()
        if row is None:
            return None
        return _state_from_column(row[0])

    def save(self, state: AgentState) -> None:
        from app.db.upsert import upsert

        with self._engine.begin() as connection:
            upsert(
                connection,
                self._table,
                {
                    "conversation_id": state.conversation_id,
                    "state_json": state.model_dump(mode="json"),
                    "updated_at": _updated_stamp(),
                },
                key="conversation_id",
                update=("state_json", "updated_at"),
            )

    def clear(self) -> None:
        with self._engine.begin() as connection:
            connection.execute(self._table.delete())

    def get_owner(self, conversation_id: str) -> str | None:
        from sqlalchemy import select

        with self._engine.connect() as connection:
            row = connection.execute(
                select(self._table.c.user_id).where(self._table.c.conversation_id == conversation_id),
            ).first()
        return row[0] if row else None

    def claim(self, conversation_id: str, user_id: str) -> bool:
        """Give an unowned conversation to ``user_id``; True if the user owns it afterwards."""
        from sqlalchemy import select

        table = self._table
        with self._engine.begin() as connection:
            connection.execute(
                table.update()
                .where(table.c.conversation_id == conversation_id, table.c.user_id.is_(None))
                .values(user_id=user_id),
            )
            row = connection.execute(
                select(table.c.user_id).where(table.c.conversation_id == conversation_id),
            ).first()
        return bool(row) and row[0] == user_id

    def list_for_user(self, user_id: str, *, limit: int = 50) -> list[ConversationSummary]:
        from sqlalchemy import select

        table = self._table
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(table.c.state_json, table.c.updated_at)
                .where(table.c.user_id == user_id)
                .order_by(table.c.updated_at.desc(), table.c.conversation_id.desc())
                .limit(limit),
            ).all()
        return [ConversationSummary(state=_state_from_column(state), updated_at=updated_at) for state, updated_at in rows]

    def delete(self, conversation_id: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(self._table.delete().where(self._table.c.conversation_id == conversation_id))


def _state_from_column(value: object) -> AgentState:
    # JSONB comes back as a dict.
    if isinstance(value, (str, bytes)):
        return AgentState.model_validate_json(value)
    return AgentState.model_validate(value)


_default_store: StateStore | None = None
_default_store_path: str | None = None


def configure_state_store(database_url: str) -> StateStore:
    """Configure and return the process-default store for this PostgreSQL database."""
    global _default_store, _default_store_path
    if _default_store is None or _default_store_path != database_url:
        _default_store = PostgresStateStore(database_url)
        _default_store_path = database_url
    return _default_store


def get_state_store() -> StateStore:
    if _default_store is None:
        from app.config import get_settings

        return configure_state_store(get_settings().database)
    return _default_store


def new_conversation_id() -> str:
    return uuid4().hex


def detect_language(message: str) -> Language:
    """Minimal language hint until intent understanding (Phase 2)."""
    lowered = message.lower()
    # Whole words only for the short hints: "nje" inside "Lushnje", or "per" inside
    # "perfect", must not turn an English message into Albanian.
    albanian_words = ("nga", "per", "për", "dua", "nje", "një", "vete", "jam ne", "dua te")
    albanian_prefixes = ("fluturim", "rezervo", "dëshiroj", "desha", "muaji", "tetor")
    if any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in albanian_words) or any(
        re.search(rf"\b{re.escape(prefix)}", lowered) for prefix in albanian_prefixes
    ):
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
