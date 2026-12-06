"""Chat endpoint — POST /chat."""

import time

from fastapi import APIRouter, Depends, HTTPException, Request

from app.agent.loop import run_chat
from app.api.auth import current_user
from app.api.history_recording import record_exchange
from app.api.ownership import authorize_conversation, claim_conversation
from app.auth.store import AuthUser
from app.core.cost import build_cost_debug_payload, session_cost
from app.core.logging import get_logger
from app.core.metrics import session_metrics
from app.core.observability import log_extra
from app.core.tracing import generate_trace_id, get_trace_id
from app.core.turn_insights import TurnInsights, collect_turn_insights
from app.guardrails.chain import run_inbound_chat_guards, run_outbound_guards
from app.guardrails.input_guard import InputGuardError
from app.models.agent import ChatRequest, ChatResponse

router = APIRouter(tags=["chat"])
logger = get_logger("api.chat")


@router.post("/chat", response_model=ChatResponse, response_model_exclude_none=True)
def chat(
    request: ChatRequest,
    http_request: Request,
    user: AuthUser = Depends(current_user),
) -> ChatResponse:
    trace_id = get_trace_id() or generate_trace_id()
    settings = http_request.app.state.settings
    authorize_conversation(http_request, user, request.conversation_id, allow_new=True)
    try:
        user_message = run_inbound_chat_guards(
            request.message,
            request.conversation_id,
            settings=settings,
        )
    except InputGuardError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    started_at = time.perf_counter()
    with collect_turn_insights() as insights:
        state, message = run_chat(
            user_message=user_message,
            trace_id=trace_id,
            conversation_id=request.conversation_id,
            settings=settings,
        )
    latency_ms = int((time.perf_counter() - started_at) * 1000)
    claim_conversation(user, state.conversation_id)

    metrics = session_metrics(state)
    cost = session_cost(state)
    logger.info(
        "chat_response",
        extra=log_extra(
            trace_id=trace_id,
            conversation_id=state.conversation_id,
            event="chat_response",
            iteration_count=metrics.iteration_count,
            tool_call_count=metrics.tool_call_count,
            llm_call_count=cost.llm_call_count,
            token_usage=cost.token_usage,
        ),
    )

    debug = None
    if settings.debug:
        debug = {"cost": build_cost_debug_payload(session=cost)}

    reply = run_outbound_guards(message, settings=settings)
    flight_options = _flight_options_payload(state)
    record_exchange(
        state.conversation_id,
        user_text=user_message,
        agent_text=reply,
        flight_options=flight_options,
    )

    return ChatResponse(
        trace_id=trace_id,
        conversation_id=state.conversation_id,
        message=reply,
        pending_approval=getattr(state, "pending_approval", None),
        flight_options=flight_options,
        thinking=build_thinking_payload(
            state,
            insights,
            trace_id=trace_id,
            settings=settings,
            reply_redacted=reply != message,
            latency_ms=latency_ms,
        ),
        debug=debug,
    )


def build_thinking_payload(
    state,
    insights: TurnInsights,
    *,
    trace_id: str,
    settings,
    reply_redacted: bool,
    latency_ms: int,
) -> dict[str, object]:
    """Summarize one turn for the "How Pilot thinks" panel (no secrets, no traveler names)."""
    if insights.fallbacks:
        mode = "limited"  # Claude was configured but failed; built-in rules answered.
    elif settings.nlu_use_mock and settings.planner_use_mock:
        mode = "offline"  # Running without Claude on purpose (demo / tests).
    else:
        mode = "claude"

    plan = getattr(state, "plan", None)
    steps = list(getattr(plan, "steps", None) or [])
    tools = [
        {
            "tool": record.tool,
            "action": record.action,
            "status": record.status,
            **({"error_code": record.error_code} if record.error_code else {}),
        }
        for record in getattr(state, "tool_history", None) or []
        if record.trace_id == trace_id
    ]
    return {
        "mode": mode,
        "fallbacks": list(insights.fallbacks),
        "understood": {
            "source": insights.understanding_source,
            "intent": insights.intent,
            "dialogue_act": insights.dialogue_act,
            "slots": insights.understood,
        },
        "plan": {
            # The plan goal is the customer's raw text, so it is left out here.
            "source": insights.plan_source,
            "status": plan.status.value if plan is not None else None,
            "steps": [
                {"id": step.id, "worker": step.worker.value, "action": step.action, "status": step.status.value}
                for step in steps
            ],
        },
        "tools": tools,
        "safety": {
            "input_checked": True,
            "awaiting_approval": getattr(state, "pending_approval", None) is not None,
            "reply_redacted": reply_redacted,
        },
        "latency_ms": latency_ms,
    }


def _flight_options_payload(state) -> dict[str, object] | None:
    """Structured flight options when this turn's reply lists flights (None otherwise)."""
    user_context = getattr(state, "user_context", None)
    if not isinstance(user_context, dict) or user_context.get("last_reply_kind") != "flight_results":
        return None
    search = state.flight_search
    if not search.results:
        return None
    return {
        "origin": search.origin,
        "destination": search.destination,
        "date": search.date,
        "return_date": search.return_date,
        "trip_type": search.trip_type,
        "passengers": search.passengers,
        "outbound": [option.model_dump() for option in search.results],
        "return": [option.model_dump() for option in search.return_results],
    }
