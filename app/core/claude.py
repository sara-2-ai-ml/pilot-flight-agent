"""One place to call Claude: model choice, prompt caching, timing.

* Small, frequent jobs (understanding a message, wording a short reply) use the fast
  model (``ANTHROPIC_FAST_MODEL``, Haiku by default). Planning keeps the main model.
* If the fast model isn't available on the account (404), Pilot falls back to the main
  model once and remembers that for the rest of the process.
* System prompts are marked for prompt caching, so the long instructions aren't
  processed from scratch on every turn.
* Each call's duration is noted for the "How Pilot thought" panel.
"""

from __future__ import annotations

import time
from typing import Any

import anthropic

from app.config import Settings
from app.core.spend import budget_reached, record_spend
from app.core.turn_insights import ClaudeCall, note_budget_reached, note_claude_call, note_progress

_unavailable_models: set[str] = set()


class DailyBudgetReached(Exception):
    """Today's Claude budget (DAILY_LLM_BUDGET_USD) is used up: use the built-in rules."""

# USD per million tokens: (input, output, 5-minute cache write, cache read).
# From https://platform.claude.com/docs/en/about-claude/pricing (Dec 2026); prompts here
# stay far below Haiku's 100K-token long-prompt tier. Unknown models → cost unknown.
MODEL_PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


def _price_for(model: str | None) -> tuple[float, float, float, float] | None:
    if not model:
        return None
    for name, price in MODEL_PRICES.items():
        if model == name or model.startswith(name):
            return price
    return None


def call_cost_usd(model: str | None, *, input_tokens: int, output_tokens: int, cache_write: int, cache_read: int) -> float | None:
    price = _price_for(model)
    if price is None:
        return None
    per_input, per_output, per_write, per_read = price
    total = input_tokens * per_input + output_tokens * per_output + cache_write * per_write + cache_read * per_read
    return round(total / 1_000_000, 6)


def _record(component: str, model: str, response: Any, started: float) -> float | None:
    usage = getattr(response, "usage", None)

    def tokens(name: str) -> int:
        value = getattr(usage, name, 0) if usage is not None else 0
        return int(value) if isinstance(value, (int, float)) else 0

    input_tokens, output_tokens = tokens("input_tokens"), tokens("output_tokens")
    cache_write, cache_read = tokens("cache_creation_input_tokens"), tokens("cache_read_input_tokens")
    cost = call_cost_usd(
        model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_write=cache_write,
        cache_read=cache_read,
    )
    note_claude_call(
        ClaudeCall(
            step=component,
            ms=int((time.perf_counter() - started) * 1000),
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            cost_usd=cost,
        )
    )
    return cost


def model_for(settings: Settings, *, fast: bool) -> str:
    fast_model = (settings.anthropic_fast_model or "").strip()
    if fast and fast_model and fast_model not in _unavailable_models:
        return fast_model
    return settings.anthropic_model


def create_message(
    client: Any,
    settings: Settings,
    *,
    component: str,
    system: str,
    user_prompt: str,
    max_tokens: int,
    fast: bool,
) -> Any:
    """``client.messages.create`` with the right model, a cached system prompt and timing.

    Raises ``DailyBudgetReached`` (before calling Claude) once today's spend has reached
    ``DAILY_LLM_BUDGET_USD``; callers fall back to the built-in rules.
    """
    if budget_reached(settings):
        note_budget_reached()
        raise DailyBudgetReached("Today's Claude budget for this demo is used up.")
    model = model_for(settings, fast=fast)
    note_progress(component)
    started = time.perf_counter()

    def call(chosen: str) -> Any:
        return client.messages.create(
            model=chosen,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_prompt}],
        )

    try:
        response = call(model)
    except anthropic.NotFoundError:
        if model == settings.anthropic_model:
            _record(component, model, None, started)
            raise
        # The fast model isn't on this account (or was retired): use the main one.
        _unavailable_models.add(model)
        model = settings.anthropic_model
        try:
            response = call(model)
        except Exception:
            _record(component, model, None, started)
            raise
    except Exception:
        _record(component, model, None, started)
        raise
    record_spend(settings, _record(component, model, response, started))
    return response
