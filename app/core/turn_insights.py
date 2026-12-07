"""What Pilot did on one chat turn — the data behind the UI's "How Pilot thinks" panel.

The agent notes facts as it runs (how the message was understood, where the plan came
from, which Claude calls fell back to the built-in rules). The /chat endpoint opens a
collector for the request and turns it into a small, user-safe summary.

Outside a collector (unit tests calling ``run_chat`` directly) every ``note_*`` call is
a no-op, so the agent never depends on this module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

Source = Literal["claude", "rules"]
Component = Literal["understanding", "planning", "phrasing"]


@dataclass
class ClaudeCall:
    step: str  # "understanding" / "planning" / "phrasing"
    ms: int
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None  # None when the model's price isn't known


@dataclass
class TurnInsights:
    understanding_source: Source | None = None
    intent: str | None = None
    dialogue_act: str | None = None
    understood: dict[str, object] = field(default_factory=dict)
    plan_source: Source | None = None
    fallbacks: list[Component] = field(default_factory=list)
    calls: list[ClaudeCall] = field(default_factory=list)  # every Claude call this turn, in order
    progress: Callable[[str], None] | None = None  # live status for streaming ("understanding", …)
    budget_reached: bool = False  # the daily Claude budget was used up this turn

    @property
    def cost_usd(self) -> float:
        return round(sum(call.cost_usd or 0.0 for call in self.calls), 6)


_current: ContextVar[TurnInsights | None] = ContextVar("pilot_turn_insights", default=None)


@contextmanager
def collect_turn_insights(progress: Callable[[str], None] | None = None) -> Iterator[TurnInsights]:
    """Collect insights for the duration of one request."""
    insights = TurnInsights(progress=progress)
    token = _current.set(insights)
    try:
        yield insights
    finally:
        _current.reset(token)


def note_understanding(slots: object, *, source: Source) -> None:
    """Record what the NLU understood from the customer's message."""
    insights = _current.get()
    if insights is None:
        return
    insights.understanding_source = source
    insights.intent = getattr(slots, "intent", None)
    act = getattr(slots, "dialogue_act", None)
    insights.dialogue_act = getattr(act, "value", act) if act is not None else None
    understood: dict[str, object] = {}
    for key in ("origin", "destination", "travel_date", "return_date", "trip_type", "passengers", "time_of_day"):
        value = getattr(slots, key, None)
        if value not in (None, ""):
            understood[key] = value
    names = getattr(slots, "passenger_names", None) or []
    if names:
        # Never echo traveler names into diagnostics — the count is enough.
        understood["traveler_names"] = len(names)
    insights.understood = understood


def note_plan(*, source: Source) -> None:
    """Record that a new plan was made this turn, and by whom."""
    insights = _current.get()
    if insights is not None:
        insights.plan_source = source


def note_fallback(component: Component) -> None:
    """Record that a Claude call failed and the built-in rules took over."""
    insights = _current.get()
    if insights is not None and component not in insights.fallbacks:
        insights.fallbacks.append(component)


def note_claude_call(call: ClaudeCall) -> None:
    """Record one Claude call: how long it took, the tokens and what it cost."""
    insights = _current.get()
    if insights is not None:
        insights.calls.append(call)


def note_budget_reached() -> None:
    """Record that the daily Claude budget stopped a call this turn."""
    insights = _current.get()
    if insights is not None:
        insights.budget_reached = True


def note_progress(stage: str) -> None:
    """Tell a streaming client what Pilot is doing right now (no-op otherwise)."""
    insights = _current.get()
    if insights is not None and insights.progress is not None:
        insights.progress(stage)


def current_turn_cost() -> float:
    """Cost of this turn's Claude calls so far, in USD (0 outside a request)."""
    insights = _current.get()
    return insights.cost_usd if insights is not None else 0.0
