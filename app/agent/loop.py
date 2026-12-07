"""Agent loop — load state, execute steps, evaluate, respond."""

import time

from app.agent.budget import AgentBudget, BudgetBaseline
from app.agent.coordinator import (
    execute_step,
    mark_plan_failed,
    prepare_step_retry,
    select_current_step,
    set_stub_failures,
)
from app.agent.approval_flow import TRIP_CLOSED_KEY
from app.agent.nlu import HOME_AIRPORT_KEY
from app.core.turn_insights import current_turn_cost
from app.agent.coverage import AIRPORT_NOTES_KEY, apply_coverage, with_airport_notes
from app.agent.conversation import (
    clear_travel_route,
    empathetic_recovery_message,
    handle_idle_conversation,
    change_of_mind_message,
    handle_turn_during_pending_approval,
    is_change_of_mind_intent,
    is_complaint_intent,
    is_off_topic_turn,
    release_flight_choice,
    pending_approval_guidance,
    reset_for_new_search,
    should_ask_for_travel_date,
    travel_date_prompt,
)
from app.agent.dialogue import (
    CHOSEN_FLIGHT_KEY,
    handle_dialogue_act,
    invalidate_results,
    search_inputs_changed,
)
from app.tools.flight_service import parse_flight_number
from app.agent.nlu import (
    NluError,
    apply_travel_slots,
    clarification_message_for_slots,
    extract_travel_slots,
    get_nlu_extractor,
    prepare_route_update,
    should_apply_nlu_clarification,
)
from app.agent.travel_details import (
    ensure_travel_defaults,
    handle_preferences_clarification,
    handle_travel_details_clarification,
)
from app.agent.planning import Planner, PlanningError, ensure_plan
from app.agent.replanning import replan_for_state, set_stub_replan
from app.agent.reflection import (
    evaluate_and_record,
    record_failure,
    set_stub_ask_user,
    set_stub_fail_evaluation,
    user_requests_pricing,
)
from app.core.logging import get_logger
from app.core.cost import log_cost_tracking
from app.core.metrics import MetricsSnapshot, log_turn_metrics
from app.core.observability import elapsed_ms
from app.agent.state import (
    AgentState,
    StateStore,
    create_state_for_turn,
    get_state_store,
    new_conversation_id,
    update_from_user_message,
)
from app.config import Settings, get_settings
from app.models.agent import EvaluationStatus, Language

_BUDGET_EXCEEDED_MESSAGE = "Agent budget exceeded. Please start a new conversation."
_FAILURE_MESSAGE = "I couldn't complete your request. Please try again or start a new conversation."
_PLANNING_FAILURE_MESSAGE = (
    "I couldn't create a plan for this request. Please try rephrasing your message."
)
_NLU_FAILURE_MESSAGE = (
    "I couldn't understand your request right now. Please try again in a moment."
)
_logger = get_logger("agent.loop")
_DEFAULT_READY_MESSAGE = "I'm ready to help. What would you like to do next?"

# Albanian versions of the fixed replies above (the English ones stay as they were).
_SQ_MESSAGES = {
    _BUDGET_EXCEEDED_MESSAGE: "Kjo bisedë arriti kufirin e saj. Ju lutem filloni një bisedë të re.",
    _FAILURE_MESSAGE: "Nuk arrita ta përfundoj kërkesën. Provoni përsëri ose filloni një bisedë të re.",
    _PLANNING_FAILURE_MESSAGE: "Nuk arrita të bëj një plan për këtë kërkesë. Provoni ta shkruani ndryshe.",
    _NLU_FAILURE_MESSAGE: "Nuk arrita ta kuptoj kërkesën tani. Provoni përsëri pas pak.",
    _DEFAULT_READY_MESSAGE: "Jam gati të ndihmoj. Çfarë dëshiron të bëjmë tani?",
}


def in_language(state: AgentState, message: str) -> str:
    """The Albanian version of a fixed reply when the customer writes Albanian."""
    if state.language == Language.SQ:
        return _SQ_MESSAGES.get(message, message)
    return message


def format_user_response(step_messages: list[str]) -> str:
    """Turn internal step messages into a user-facing reply."""
    visible = [message for message in step_messages if message]
    if not visible:
        return _DEFAULT_READY_MESSAGE
    if len(visible) == 1:
        return visible[0]
    return "\n\n".join(visible)


def _handle_retry(
    state: AgentState,
    step_id: str,
    max_step_retries: int,
) -> bool:
    """Track retry count. Returns True if the loop should retry the same step."""
    retries = state.step_retry_counts.get(step_id, 0) + 1
    state.step_retry_counts[step_id] = retries
    return retries < max_step_retries


def _execute_plan_until_pause(
    state: AgentState,
    budget: AgentBudget,
    budget_baseline: BudgetBaseline,
    base_response: str,
    *,
    max_step_retries: int,
    max_replan_attempts: int,
    planner: Planner | None = None,
    settings: Settings | None = None,
) -> str:
    """Execute plan steps while evaluator allows progress and budget permits."""
    step_messages: list[str] = []
    ask_message: str | None = None
    fail_message: str | None = None
    turn_iterations = 0

    while True:
        if budget.is_exceeded(
            state,
            turn_iterations=turn_iterations,
            baseline=budget_baseline,
        ):
            break

        step = select_current_step(state)
        if step is None:
            break

        turn_iterations += 1
        message, _success = execute_step(state, step)
        step_messages.append(message)
        if state.pending_approval is not None:
            break

        evaluation = evaluate_and_record(state)

        if evaluation.status == EvaluationStatus.CONTINUE:
            state.step_retry_counts.pop(step.id, None)
            continue

        if evaluation.status == EvaluationStatus.RETRY:
            prepare_step_retry(state.plan.steps[state.plan.current_step])
            if _handle_retry(state, step.id, max_step_retries):
                continue

            failure = record_failure(
                state,
                issue=f"Step '{step.id}' exceeded max retries ({max_step_retries}).",
                message="I couldn't complete this step after several attempts.",
                step_id=step.id,
            )
            mark_plan_failed(state)
            fail_message = failure.message or _FAILURE_MESSAGE
            break

        if evaluation.status == EvaluationStatus.REPLAN:
            if state.replan_count >= max_replan_attempts:
                failure = record_failure(
                    state,
                    issue=f"Exceeded max replan attempts ({max_replan_attempts}).",
                    message="I couldn't find a workable plan after several adjustments.",
                    step_id=step.id,
                )
                mark_plan_failed(state)
                fail_message = failure.message or _FAILURE_MESSAGE
                break

            replan_for_state(state, planner=planner, settings=settings)
            step_messages.append("Replanned with updated strategy.")
            continue

        if evaluation.status == EvaluationStatus.ASK_USER:
            ask_message = evaluation.message or "I need more information to continue."
            state.pending_question = ask_message
            break

        if evaluation.status == EvaluationStatus.FAIL:
            mark_plan_failed(state)
            fail_message = evaluation.message or _FAILURE_MESSAGE
            break

        break

    if ask_message is not None:
        return ask_message

    if fail_message is not None:
        return fail_message

    return format_user_response(step_messages)


def _hide_route(state: AgentState) -> tuple[str | None, str | None, str | None, str | None]:
    search = state.flight_search
    route = (search.origin, search.destination, search.date, search.return_date)
    search.origin = search.destination = search.date = search.return_date = None
    return route


def _restore_route(state: AgentState, route: tuple[str | None, str | None, str | None, str | None]) -> None:
    search = state.flight_search
    origin, destination, date, return_date = route
    search.origin = search.origin or origin
    search.destination = search.destination or destination
    search.date = search.date or date
    search.return_date = search.return_date or return_date


def run_chat(
    *,
    user_message: str,
    trace_id: str,
    conversation_id: str | None = None,
    settings: Settings | None = None,
    store: StateStore | None = None,
    planner: Planner | None = None,
    stub_failures: dict[str, int] | None = None,
    stub_replan: list[str] | None = None,
    stub_ask_user: list[str] | None = None,
    stub_fail_evaluation: list[str] | None = None,
    home_airport: str | None = None,
    reply_language: str | None = None,
) -> tuple[AgentState, str]:
    """Load session state, apply one turn, persist, return response text.

    Callers from HTTP handlers must run ``run_inbound_chat_guards()`` first.
    Direct test calls may pass already-normalized input.
    """
    resolved_settings = settings or get_settings()
    from app.agent.workers import configure_worker_registry

    configure_worker_registry(resolved_settings)
    resolved_store = store or get_state_store()
    budget = AgentBudget.from_settings(resolved_settings)
    conv_id = conversation_id or new_conversation_id()

    state = resolved_store.get(conv_id)
    if state is None:
        state = create_state_for_turn(
            conversation_id=conv_id,
            trace_id=trace_id,
            user_message=user_message,
        )
    else:
        update_from_user_message(state, user_message=user_message, trace_id=trace_id)
    # A message the website wrote itself (search form, quick reply) carries the visitor's
    # chosen language; typed messages keep the language they were written in.
    if reply_language in {Language.EN.value, Language.SQ.value}:
        state.language = Language(reply_language)
    # Per-turn marker set when this turn's reply lists flights (read by the API layer).
    state.user_context.pop("last_reply_kind", None)
    state.user_context.pop("results_focus", None)
    user_requests_pricing(state)  # remembers a price question until the search runs
    state.user_context.pop(CHOSEN_FLIGHT_KEY, None)
    # The user's usual departure airport (from earlier searches), offered when Pilot asks
    # "where from?" — see app/agent/preferences.py.
    if home_airport:
        state.user_context[HOME_AIRPORT_KEY] = home_airport.upper()
    else:
        state.user_context.pop(HOME_AIRPORT_KEY, None)

    if stub_failures:
        set_stub_failures(state, stub_failures)
    if stub_replan:
        set_stub_replan(state, stub_replan)
    if stub_ask_user:
        set_stub_ask_user(state, stub_ask_user)
    if stub_fail_evaluation:
        set_stub_fail_evaluation(state, stub_fail_evaluation)

    metrics_snapshot = MetricsSnapshot(state)
    budget_baseline = BudgetBaseline.from_state(state)
    turn_started_at = time.perf_counter()

    def finish(state: AgentState, message: str, *, with_turn_cost: bool = False) -> tuple[AgentState, str]:
        """Persist the turn, log metrics and cost, and return the reply."""
        state.iteration_count += 1
        state.llm_cost_usd = round(state.llm_cost_usd + current_turn_cost(), 6)
        message = with_airport_notes(state, in_language(state, message))
        resolved_store.save(state)
        turn = log_turn_metrics(
            _logger,
            state=state,
            snapshot=metrics_snapshot,
            latency_ms=elapsed_ms(turn_started_at),
            trace_id=trace_id,
        )
        if with_turn_cost:
            log_cost_tracking(_logger, state=state, trace_id=trace_id, turn=turn)
        else:
            log_cost_tracking(_logger, state=state, trace_id=trace_id)
        return state, message

    def run_plan() -> str:
        response = _execute_plan_until_pause(
            state,
            budget,
            budget_baseline,
            f"Pilot received: {user_message}",
            max_step_retries=resolved_settings.max_step_retries,
            max_replan_attempts=resolved_settings.max_replan_attempts,
            planner=resolved_planner,
            settings=resolved_settings,
        )
        if response == _DEFAULT_READY_MESSAGE:
            idle_reply = handle_idle_conversation(state, slots)
            if idle_reply is not None:
                response = idle_reply
            elif state.pending_approval is not None:
                response = pending_approval_guidance(state)
            else:
                from app.agent.conversational_prompts import generate_agent_message

                response = generate_agent_message(state, "idle_ready")  # in the customer's language
        return response

    if budget.is_exceeded(state, turn_iterations=0, baseline=budget_baseline):
        state.iteration_count += 1
        resolved_store.save(state)
        return state, in_language(state, _BUDGET_EXCEEDED_MESSAGE)

    resolved_planner = planner or None
    nlu_extractor = get_nlu_extractor(settings=resolved_settings)
    # After a booking was made or cancelled, a new route is a new trip. The old route is
    # hidden while the message is understood, so it can't mix in (old FCO→BRU + "rome"
    # used to give "same airport"); it comes back if the user is still on that trip.
    trip_closed = bool(state.user_context.get(TRIP_CLOSED_KEY))
    old_route = _hide_route(state) if trip_closed else None
    try:
        slots = extract_travel_slots(
            state,
            extractor=nlu_extractor,
            settings=resolved_settings,
        )
    except NluError as exc:
        _logger.warning(
            "nlu_failed",
            extra={"trace_id": trace_id, "event": "nlu_failed", "issue": str(exc)},
        )
        if old_route is not None:
            _restore_route(state, old_route)
        return finish(state, _NLU_FAILURE_MESSAGE)
    if old_route is not None:
        still_on_old_trip = slots.dialogue_act in {"select_flight", "ask_about_flights", "change_dates"}
        if (slots.origin or slots.destination) and not still_on_old_trip:
            reset_for_new_search(state)  # new trip: old results, booking and details go too
            state.user_context.pop(TRIP_CLOSED_KEY, None)
        else:
            _restore_route(state, old_route)
            if still_on_old_trip:
                state.user_context.pop(TRIP_CLOSED_KEY, None)

    # Europe only, nearest airports for towns without one (see app/agent/coverage.py).
    coverage = apply_coverage(state, slots)
    slots = coverage.slots
    if coverage.notes:
        state.user_context[AIRPORT_NOTES_KEY] = "\n".join(coverage.notes)
    if coverage.reply is not None:
        if coverage.outside_side == "destination":
            state.flight_search.destination = None
        elif coverage.outside_side == "origin":
            state.flight_search.origin = None
        invalidate_results(state)
        apply_travel_slots(state, slots)
        state.pending_question = coverage.reply
        return finish(state, coverage.reply)

    # Dialogue acts: picking a listed flight, questions about the list, cancel,
    # start over, change dates/route. Understood by Claude, with rules as fallback.
    outcome = handle_dialogue_act(state, slots)
    if outcome.reply is not None:
        state.pending_question = outcome.reply
        return finish(state, outcome.reply)
    if outcome.run_plan:
        return finish(state, run_plan(), with_turn_cost=True)
    if outcome.slot_updates:
        slots = slots.model_copy(update=outcome.slot_updates)

    if slots.dialogue_act == "change_mind" or (
        slots.dialogue_act is None
        and is_change_of_mind_intent(user_message)
        and not slots.has_route
        and not slots.travel_date
        and parse_flight_number(user_message) is None
    ):
        # "I changed my mind / another flight" must never silently pick a flight.
        release_flight_choice(state)
        message = change_of_mind_message(state)
        state.pending_question = message
        return finish(state, message)

    if is_complaint_intent(user_message):
        reset_for_new_search(state)
        clear_travel_route(state)
        message = empathetic_recovery_message(state)
        state.pending_question = message
        return finish(state, message)

    if is_off_topic_turn(state, slots):
        # Nothing about a trip ("ku je ti"): answer honestly, keep what we have, steer back.
        from app.agent.conversational_prompts import generate_agent_message

        message = generate_agent_message(
            state,
            "no_travel_info",
            origin=state.flight_search.origin,
            destination=state.flight_search.destination,
        )
        state.pending_question = message
        return finish(state, message)

    if search_inputs_changed(state, slots):
        # New date/route/passengers: the listed flights are stale, search again.
        invalidate_results(state)

    prepare_route_update(state, slots)

    if should_apply_nlu_clarification(state, slots):
        apply_travel_slots(state, slots)
        message = clarification_message_for_slots(state, slots, settings=resolved_settings)
        state.pending_question = message
        return finish(state, message)

    if not state.flight_search.date and should_ask_for_travel_date(slots, user_message):
        apply_travel_slots(state, slots)
        message = travel_date_prompt(state)
        state.pending_question = message
        return finish(state, message)

    trip_details_reply = handle_travel_details_clarification(state, slots)
    if trip_details_reply is not None:
        apply_travel_slots(state, slots)
        state.pending_question = trip_details_reply
        return finish(state, trip_details_reply)

    preferences_reply = handle_preferences_clarification(state, slots)
    if preferences_reply is not None:
        apply_travel_slots(state, slots)
        state.pending_question = preferences_reply
        return finish(state, preferences_reply)

    approval_reply = handle_turn_during_pending_approval(state, slots)
    if approval_reply is not None:
        return finish(state, approval_reply)

    apply_travel_slots(state, slots)
    ensure_travel_defaults(state, slots, message=user_message)

    try:
        ensure_plan(state, planner=resolved_planner, settings=resolved_settings)
    except PlanningError as exc:
        _logger.warning(
            "planning_failed",
            extra={"trace_id": trace_id, "event": "planning_failed", "issue": str(exc)},
        )
        message = clarification_message_for_slots(state, slots, settings=resolved_settings)
        state.pending_question = message
        return finish(state, message)

    if not state.plan.steps:
        idle_reply = handle_idle_conversation(state, slots)
        message = idle_reply or clarification_message_for_slots(
            state,
            slots,
            settings=resolved_settings,
        )
        state.pending_question = message
        return finish(state, message)

    return finish(state, run_plan(), with_turn_cost=True)
