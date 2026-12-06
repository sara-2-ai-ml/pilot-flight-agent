"""AgentBudget tests — Phase 1.5."""

from unittest.mock import MagicMock

from app.agent.budget import AgentBudget, BudgetBaseline
from app.agent.state import AgentState
from app.config import Settings


def test_budget_not_exceeded_within_limits() -> None:
    budget = AgentBudget.from_settings(Settings(max_iterations=8))
    state = AgentState.new(conversation_id="c1", trace_id="t1")
    state.iteration_count = 7

    assert budget.is_exceeded(state) is False


def test_budget_exceeded_when_iterations_over_limit() -> None:
    budget = AgentBudget.from_settings(Settings(max_iterations=8))
    state = AgentState.new(conversation_id="c1", trace_id="t1")
    state.iteration_count = 8

    assert budget.is_exceeded(state) is True


def test_budget_can_use_turn_local_iteration_count() -> None:
    budget = AgentBudget.from_settings(Settings(max_iterations=2))
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    state.iteration_count = 50

    assert budget.is_exceeded(state, turn_iterations=1) is False
    assert budget.is_exceeded(state, turn_iterations=2) is True


def test_budget_usage_is_measured_from_turn_baseline() -> None:
    budget = AgentBudget.from_settings(
        Settings(max_llm_calls=1, max_tool_calls=1, max_tokens=100),
    )
    state = AgentState.new(conversation_id="conv1", trace_id="trace1")
    state.llm_call_count = 20
    state.tool_history = [MagicMock() for _ in range(20)]
    state.token_usage = 50_000
    baseline = BudgetBaseline.from_state(state)

    assert budget.is_exceeded(state, turn_iterations=0, baseline=baseline) is False

    state.llm_call_count += 2
    assert budget.is_exceeded(state, turn_iterations=0, baseline=baseline) is True
