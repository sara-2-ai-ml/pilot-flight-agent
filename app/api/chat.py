"""Chat endpoints — POST /chat, and POST /chat/stream (same turn, with live status)."""

import contextvars
import json
import queue
import threading
import time
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.agent.loop import run_chat
from app.agent.preferences import get_preference_store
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
    trace_id, settings, user_message = _accept_message(request, http_request, user)
    started_at = time.perf_counter()
    with collect_turn_insights() as insights:
        state, message = run_chat(
            user_message=user_message,
            trace_id=trace_id,
            conversation_id=request.conversation_id,
            settings=settings,
            home_airport=_home_airport(user),
            reply_language=request.reply_language,
        )
    return _build_response(
        state,
        message,
        insights,
        user=user,
        user_message=user_message,
        trace_id=trace_id,
        settings=settings,
        latency_ms=int((time.perf_counter() - started_at) * 1000),
    )


@router.post("/chat/stream")
def chat_stream(
    request: ChatRequest,
    http_request: Request,
    user: AuthUser = Depends(current_user),
) -> StreamingResponse:
    """The same turn as POST /chat, as Server-Sent Events.

    While Pilot works it sends ``status`` events ("understanding", "planning",
    "searching", "phrasing") so the UI can show what's happening; then one ``done``
    event with the exact ChatResponse body. The reply is sent whole, after the output
    guardrails have checked it — streaming raw model tokens would skip those checks.
    """
    trace_id, settings, user_message = _accept_message(request, http_request, user)
    events: queue.Queue[tuple[str, object] | None] = queue.Queue()

    def work() -> None:
        started_at = time.perf_counter()
        try:
            with collect_turn_insights(progress=lambda stage: events.put(("status", {"stage": stage}))) as insights:
                state, message = run_chat(
                    user_message=user_message,
                    trace_id=trace_id,
                    conversation_id=request.conversation_id,
                    settings=settings,
                    home_airport=_home_airport(user),
                    reply_language=request.reply_language,
                )
            response = _build_response(
                state,
                message,
                insights,
                user=user,
                user_message=user_message,
                trace_id=trace_id,
                settings=settings,
                latency_ms=int((time.perf_counter() - started_at) * 1000),
            )
            events.put(("done", response.model_dump(mode="json", exclude_none=True)))
        except Exception:  # noqa: BLE001 - reported to the client as one error event
            logger.exception("chat_stream_failed", extra=log_extra(trace_id=trace_id, event="chat_stream_failed"))
            events.put(("error", {"detail": "Something went wrong. Please try again.", "trace_id": trace_id}))
        finally:
            events.put(None)

    # Run the turn on its own thread, keeping this request's context (trace id, settings).
    threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True).start()

    def stream() -> Iterator[str]:
        yield _sse("status", {"stage": "received"})
        while (event := events.get()) is not None:
            yield _sse(*event)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _home_airport(user: AuthUser) -> str | None:
    """The user's usual departure airport, if Pilot has learned one (never fatal)."""
    try:
        return get_preference_store().get(user.id).home_airport
    except Exception:  # noqa: BLE001 - preferences are a nicety, never block a reply
        logger.warning("preferences_unavailable", extra=log_extra(event="preferences_unavailable"))
        return None


def _learn_from_turn(user: AuthUser, state, flight_options: dict[str, object] | None) -> None:
    """Each search shown to the user counts towards their usual departure airport."""
    if not flight_options:
        return
    try:
        get_preference_store().record_search(user.id, origin=str(flight_options.get("origin") or "") or None)
    except Exception:  # noqa: BLE001
        logger.warning("preferences_not_saved", extra=log_extra(event="preferences_not_saved"))


def _sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _accept_message(request: ChatRequest, http_request: Request, user: AuthUser) -> tuple[str, object, str]:
    """Ownership and inbound guardrails, before any agent work starts."""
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
    return trace_id, settings, user_message


def _build_response(
    state,
    message: str,
    insights: TurnInsights,
    *,
    user: AuthUser,
    user_message: str,
    trace_id: str,
    settings,
    latency_ms: int,
) -> ChatResponse:
    """Claim, log, guard, record history and build the reply (shared by both endpoints)."""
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
            turn_cost_usd=insights.cost_usd,
        ),
    )

    debug = None
    if settings.debug:
        debug = {"cost": build_cost_debug_payload(session=cost)}

    reply = run_outbound_guards(message, settings=settings)
    flight_options = _flight_options_payload(state)
    _learn_from_turn(user, state, flight_options)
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
        trip=current_trip(state),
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


def current_trip(state) -> dict[str, object] | None:
    """The trip the flights on screen belong to (None once it's closed or replaced)."""
    search = getattr(state, "flight_search", None)
    if search is None or not search.results or not (search.origin and search.destination):
        return None
    return {
        "origin": search.origin,
        "destination": search.destination,
        "date": search.date,
        "return_date": search.return_date,
        "passengers": search.passengers,
    }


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
        # Why Pilot is limited, when it is: "daily_budget" means the demo's Claude budget
        # for today is used up (not an outage).
        **({"limited_reason": "daily_budget"} if mode == "limited" and insights.budget_reached else {}),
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
        "calls": [
            {
                "step": call.step,
                "ms": call.ms,
                "model": call.model,
                "input_tokens": call.input_tokens + call.cache_read_tokens + call.cache_write_tokens,
                "cached_tokens": call.cache_read_tokens,
                "output_tokens": call.output_tokens,
                "cost_usd": call.cost_usd,
            }
            for call in insights.calls
        ],
        "cost_usd": insights.cost_usd,
        "conversation_cost_usd": round(getattr(state, "llm_cost_usd", 0.0) or 0.0, 6),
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
        # The flight card speaks the customer's language too.
        "language": getattr(getattr(state, "language", None), "value", None),
        # "cheapest" when the customer asked about price: the card points it out (never picks it).
        "focus": user_context.get("results_focus"),
    }
