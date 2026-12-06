"""Agent budget — iteration, LLM, tool, latency, and token limits."""

from dataclasses import dataclass

from app.agent.state import AgentState
from app.config import Settings


@dataclass(frozen=True)
class BudgetBaseline:
    """Cumulative counters captured when a user turn begins."""

    llm_calls: int
    tool_calls: int
    tokens: int

    @classmethod
    def from_state(cls, state: AgentState) -> "BudgetBaseline":
        return cls(
            llm_calls=state.llm_call_count,
            tool_calls=len(state.tool_history),
            tokens=state.token_usage,
        )


@dataclass(frozen=True)
class AgentBudget:
    max_iterations: int
    max_llm_calls: int
    max_tool_calls: int
    max_tokens: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "AgentBudget":
        return cls(
            max_iterations=settings.max_iterations,
            max_llm_calls=settings.max_llm_calls,
            max_tool_calls=settings.max_tool_calls,
            max_tokens=settings.max_tokens,
        )

    def is_exceeded(
        self,
        state: AgentState,
        *,
        turn_iterations: int | None = None,
        baseline: BudgetBaseline | None = None,
    ) -> bool:
        iterations = state.iteration_count if turn_iterations is None else turn_iterations
        llm_calls = state.llm_call_count - (baseline.llm_calls if baseline else 0)
        tool_calls = len(state.tool_history) - (baseline.tool_calls if baseline else 0)
        tokens = state.token_usage - (baseline.tokens if baseline else 0)
        return (
            iterations >= self.max_iterations
            or llm_calls > self.max_llm_calls
            or tool_calls > self.max_tool_calls
            or tokens > self.max_tokens
        )
