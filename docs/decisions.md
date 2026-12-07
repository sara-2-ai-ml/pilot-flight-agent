# Architecture Decision Records

Design decisions for the Pilot Flight Agent pilot. Each record captures **context**, the **decision**, and **consequences** so future changes stay intentional.

Status key: **Accepted** — implemented and current.

---

## ADR-001 — Structured JSON planning

**Status:** Accepted

**Context:** Free-form LLM agents are hard to test, observe, and constrain. We need predictable step ordering (search before validate before book) and a stable contract for workers.

**Decision:** The planner returns a validated `Plan` JSON object (`goal`, `steps[]` with `worker`, `action`, `depends_on`) — not open-ended tool-calling prose. A mock planner (`PLANNER_USE_MOCK=true`) and an Anthropic-backed planner share the same schema.

**Consequences:**

- Plans are inspectable in `AgentState` and eval datasets
- Coordinator can enforce dependency order without parsing LLM text
- Invalid planner output fails fast with `PlanningError`
- LLM cost is bounded to planning/replanning, not every micro-step

**References:** `app/agent/planning.py`, `app/models/planning.py`

---

## ADR-002 — AgentState as single source of truth

**Status:** Accepted

**Context:** Multi-turn chat needs session memory: plan progress, flight results, pending approval, tool history, and budget counters. Scattering this across request locals or worker globals makes HITL and evals unreliable.

**Decision:** One `AgentState` Pydantic model per `conversation_id` holds all session data. HTTP handlers and `run_chat()` read/write through a `StateStore` interface. The application default is PostgreSQL JSONB through `DATABASE_URL`, while `InMemoryStateStore` remains available for isolated tests and dependency injection.

**Consequences:**

- `/chat`, `/approvals/*`, and eval runners share consistent state
- Restarting the process clears sessions (acceptable for pilot/dev)
- Tests can inject or reset state via the store API

**References:** `app/agent/state.py`, `app/agent/loop.py`

---

## ADR-003 — Coordinator + domain workers

**Status:** Accepted

**Context:** Flight search and booking have different failure modes, permissions, and side effects. A monolithic “agent function” would mix orchestration with domain logic.

**Decision:** The **coordinator** selects plan steps, enforces READ vs WRITE gates, and delegates to **workers** (`FlightWorker`, `BookingWorker`) via a shared `execute(action, state)` contract. Workers call tools only through the tool adapter — never the database or HTTP directly from the coordinator.

**Consequences:**

- Workers are unit-testable in isolation
- New domains add a worker + plan actions without rewriting the loop
- Coordinator stays thin: no business rules about fares or bookings

**References:** `app/agent/coordinator.py`, `app/agent/workers/`

---

## ADR-004 — Tool adapter: direct vs MCP

**Status:** Accepted

**Context:** We want local development without subprocess overhead, but also a credible MCP integration path for demo and future tool hosting.

**Decision:** Workers depend on `ToolAdapter` (`DirectToolAdapter` | `McpToolAdapter`). Mode is selected by `TOOLS_MODE=direct|mcp`. MCP uses stdio subprocess servers under `app/mcp/servers/`; optional `MCP_USE_INPROCESS` supports in-process clients in tests.

**Consequences:**

- Same worker code runs in both modes
- Switching modes is configuration-only
- MCP adds latency and process management; direct mode is the default for dev

**References:** `app/tools/adapters/`, `app/mcp/client.py`, `app/config.py`

---

## ADR-005 — Human-in-the-loop for WRITE tools

**Status:** Accepted

**Context:** Booking creation mutates persistent state and may incur real cost. Autonomous WRITE without user consent is unacceptable for a pilot booking agent.

**Decision:** Tools are classified READ or WRITE in a central registry. READ actions (`search_flights`, `validate_options`) execute during `/chat`. WRITE actions (`create_booking`) **never** persist during `/chat`; the coordinator queues `pending_approval` and stops the turn. Persistence happens only after `POST /approvals/confirm`. Cancel clears approval without creating a booking row.

**Consequences:**

- Evals can assert “no unauthorized write” as a safety metric
- UX requires a two-step confirm flow for bookings
- Approval payload is structured and auditable before confirm

**References:** `app/guardrails/permissions.py`, `app/guardrails/approval.py`, `app/api/approvals.py`

---

## ADR-006 — Guardrails at the API boundary

**Status:** Accepted

**Context:** Prompt-only safety is bypassable once tools exist. Injection, rate abuse, and leaky responses must be blocked regardless of planner or worker behavior.

**Decision:** Run a fixed **inbound** chain before `run_chat()` and an **outbound** chain before every user-visible response: validation, injection heuristics, IP and per-conversation rate limits, output filtering, and PII redaction. Guards live in `app/guardrails/` and are orchestrated from `chain.py`, not embedded in workers.

**Consequences:**

- Security policy is centralized and testable (`tests/test_security.py`)
- Middleware handles IP limits; handlers handle conversation limits
- Logs apply PII redaction independently of API responses

**References:** `docs/guardrails.md`, `app/guardrails/chain.py`

---

## ADR-007 — Mock-by-default for planner and flights

**Status:** Accepted

**Context:** Contributors and CI should run the full stack without API keys, network flakiness, or LLM spend.

**Decision:** Default settings use `PLANNER_USE_MOCK=true` and `FLIGHT_API_USE_MOCK=true`. Mock planner emits a standard search → validate → book plan; mock flight service returns deterministic fixtures. Live Anthropic and Lufthansa paths are opt-in via environment variables.

**Consequences:**

- README quick start works with zero secrets
- Eval regression runs are reproducible
- Live-mode behavior must be validated separately before production use

**References:** `app/config.py`, `app/tools/flight_service.py`, `README.md`

---

## ADR-008 — Reflection loop with explicit outcomes

**Status:** Accepted

**Context:** Tool and worker failures need structured recovery instead of unbounded retries or silent stalls.

**Decision:** After each step, the evaluator returns one of: `CONTINUE`, `RETRY`, `REPLAN`, `ASK_USER`, or `FAIL`. Retries and replans are capped (`MAX_STEP_RETRIES`, `MAX_REPLAN_ATTEMPTS`). `ASK_USER` sets `pending_question` (e.g. price-preference clarification). Terminal failures map to user-safe messages, not stack traces.

**Consequences:**

- Loop behavior is deterministic enough for trajectory evals
- Price-intent heuristics support EN and SQ keywords
- Circuit-open and terminal worker errors surface as `FAIL`, not raw exceptions

**References:** `app/agent/reflection.py`, `app/agent/replanning.py`, `app/agent/loop.py`

---

## ADR-009 — PostgreSQL for durable application state

**Status:** Accepted

**Context:** The pilot needs durable users, sessions, owned conversations, bookings, audit history, JSONB state, and idempotent writes.

**Decision:** Store all durable application data in PostgreSQL configured by `DATABASE_URL`. SQLAlchemy Core defines the schema and Alembic applies migrations. Tests require a separate `TEST_DATABASE_URL` whose database name contains `test`.

**Consequences:**

- Single-file DB is easy to reset in dev and isolate per eval case
- Not suitable for high-concurrency multi-instance deployment without external DB
- File path must stay consistent when workers run in MCP subprocess mode

**References:** `app/tools/booking_store.py`, `app/tools/booking_audit.py`

---

## ADR-010 — Agent budget limits

**Status:** Accepted

**Context:** Adversarial input, planner loops, or flaky tools could otherwise consume unbounded LLM calls, tool calls, tokens, or wall time.

**Decision:** `AgentState` tracks iteration, LLM, tool, token, and latency usage against configurable ceilings (`MAX_ITERATIONS`, `MAX_LLM_CALLS`, `MAX_TOOL_CALLS`, `MAX_TOKENS`, `MAX_LATENCY_SECONDS`). The loop stops when a budget is exhausted.

**Consequences:**

- Predictable worst-case cost per conversation
- Eval runner can disable rate limits but still respects agent budgets
- Tuning budgets affects success rate on complex multi-turn flows

**References:** `app/agent/budget.py`, `app/config.py`

---

## ADR-011 — Idempotent booking writes

**Status:** Accepted

**Context:** Network retries, double-clicks on confirm, or client replays could create duplicate bookings for the same approval.

**Decision:** `create_booking` accepts an `idempotency_key` derived from the approval context. Repeated confirms with the same key return the original booking without a second insert.

**Consequences:**

- Confirm endpoint is safe to retry
- Keys must be stable for the lifetime of a pending approval
- Tests cover duplicate confirm behavior

**References:** `app/core/idempotency.py`, `app/tools/booking_service.py`, `app/api/approvals.py`

---

## ADR-012 — HTTP eval runner with isolated state

**Status:** Accepted

**Context:** Unit tests alone do not prove end-to-end behavior across guards, loop, HITL, and persistence. Eval cases need repeatable runs without cross-case pollution.

**Decision:** `evals/runners/http_runner.py` drives the FastAPI app through its HTTP boundary. Cases use isolated conversation IDs in the disposable PostgreSQL test database and disable rate limits for throughput. Metrics score outcome, trajectory, and safety per case; the regression gate enforces minimum scores on a curated set.

**Consequences:**

- Evals catch integration regressions that mocks miss
- Slower than unit tests; intended for CI nightly or pre-release
- Case isolation depends on per-case DB paths and fresh conversation IDs

**References:** `evals/runners/http_runner.py`, `evals/regression.py`, `evals/metrics/scoring.py`

---

## ADR-013 — Thin HTTP layer

**Status:** Accepted

**Context:** FastAPI routes should not duplicate agent logic, guard rules, or approval semantics.

**Decision:** Routers in `app/api/` validate HTTP input, run guard chains, call `run_chat()` or approval helpers, and map domain errors to status codes. Business logic remains in `app/agent/`, `app/tools/`, and `app/guardrails/`.

**Consequences:**

- OpenAPI surface stays small and stable
- Same agent core could be fronted by CLI or queue workers later
- Integration tests target `/chat` as the primary contract

**References:** `app/api/chat.py`, `app/api/approvals.py`, `app/main.py`

---

## ADR-014 — Europe-only coverage with the nearest airport

**Status:** Accepted

**Context:** Users name towns, not airports ("Lushnjë", "Fier"), whole countries ("Greece"), or places Pilot can't serve ("Toronto"). Guessing silently gives wrong trips; refusing gives dead ends.

**Decision:** Coverage is limited to a curated European table (124 airports in 39 countries). A town without an airport maps to the nearest airport by distance, and Pilot says so in the reply. A country asks which city, offering its main airports. A place outside Europe gets a plain answer that Pilot covers Europe only, instead of an error.

**Consequences:**

- Every route the planner sees is serviceable
- Users always know when Pilot swapped their town for an airport
- Adding a region later means extending the table, not the agent

**References:** `app/core/europe_airports.py`, `app/agent/coverage.py`, `tests/test_coverage.py`

---

## ADR-015 — Two Claude models behind one entry point

**Status:** Accepted

**Context:** A single large model for every step made replies slow (several seconds per turn). Understanding a message and wording a short reply don't need the planner's model.

**Decision:** Every Claude call goes through `create_message()`. Understanding and reply wording use the fast model (`ANTHROPIC_FAST_MODEL`, Haiku 5.5); planning uses `ANTHROPIC_MODEL` (Sonnet 5.5). The fixed system instructions are cached (`cache_control: ephemeral`), JSON output is kept compact, and a retired or unavailable fast model falls back to the main model. Each call is recorded with its tokens and an estimated cost from `MODEL_PRICES`.

**Consequences:**

- Lower latency and cost per turn
- One place to change models, caching, and pricing
- Per-call time and cost are visible in the `thinking` payload
- Prices in `MODEL_PRICES` must be kept up to date by hand

**References:** `app/core/claude.py`, `app/core/turn_insights.py`, `app/config.py`

---

## ADR-016 — Stream progress, not tokens

**Status:** Accepted

**Context:** Users waited on a silent spinner. Streaming model tokens would feel faster, but those tokens would reach the browser before the output guardrails ran.

**Decision:** `POST /chat/stream` (Server-Sent Events) sends progress stages while the turn runs (`understanding`, `planning`, `searching`, `phrasing`) and then the whole reply once, after the outbound guards. `POST /chat` stays as the plain contract, and the UI falls back to it when streaming isn't available.

**Consequences:**

- The wait is visible without weakening the output guard
- Both endpoints share the same handler code and response body
- No word-by-word typing effect

**References:** `app/api/chat.py`, `frontend/src/api/client.ts`, `tests/test_streaming_and_cost.py`

---

## ADR-017 — Suggest learned preferences, never assume them

**Status:** Accepted

**Context:** Many users fly from the same airport. Filling it in silently would surprise someone travelling from elsewhere and would hide a decision from them.

**Decision:** After at least two searches from the same airport (and no tie), Pilot stores it as the usual departure and, when a later message has no origin, asks whether to use it again (yes / no, or name another city). A "no" is remembered for that conversation. Users can see and forget the preference (`/me/preferences`, History drawer).

**Consequences:**

- Fewer questions for repeat users, with the user still in control
- One small per-user table, separate from conversation state
- Preferences never block a reply: failures are logged and ignored

**References:** `app/agent/preferences.py`, `app/api/preferences.py`, `migrations/versions/0002_user_preferences.py`

---

## ADR-018 — Public website, sign-in on the first protected action

**Status:** Accepted

**Context:** A login wall on the first screen stops recruiters and visitors from seeing what the project does.

**Decision:** The landing page is public. The API stays fully protected; the website opens the sign-in card when the visitor first searches or chats, then continues that action after sign-in.

**Consequences:**

- Visitors can look around without an account
- No API endpoint became public
- The frontend must remember the pending action across the sign-in step

**References:** `frontend/src/App.tsx`, `frontend/src/components/LoginScreen.tsx`

---

## ADR-019 — Website language vs reply language

**Status:** Accepted

**Context:** The website has an SQ | EN switch, but people may type in either language regardless of the switch. Some messages are written by the website itself (search form, quick replies), in fixed English commands.

**Decision:** The UI text follows the switch (remembered in the browser; Albanian browsers start in Albanian). Typed messages are answered in the language they're written in. Messages the website writes carry `reply_language`, so their answers follow the switch.

**Consequences:**

- Pilot answers the way the person writes, and website buttons stay in the chosen language
- Website commands stay in one fixed form that the parser understands
- Albanian dates are spelled out in code, because some browsers lack Albanian date names

**References:** `frontend/src/i18n.tsx`, `app/models/agent.py` (`ChatRequest.reply_language`), `app/agent/loop.py`

---

## ADR-020 — Point out the cheapest flight, never pick it

**Status:** Accepted

**Context:** "Book the cheapest flight" could be read as permission to choose. But the cheapest flight may leave at a bad hour or have worse conditions, and which flight to take is the customer's decision.

**Decision:** A price question lists every flight, marks the cheapest on the card (`flight_options.focus = "cheapest"`), and says which one it is. Nothing is selected and no approval is queued until the customer picks a flight. If Pilot first has to ask about the trip, the price question is remembered until the search runs. With a schedule-only flight API (no fares), Pilot says so and offers the schedule.

**Consequences:**

- The customer stays in charge of the choice, in line with HITL (ADR-005)
- One extra click for customers who really wanted the cheapest
- The 'ambiguous-cheapest-fare' eval now expects the listed flights with the cheapest pointed out

**References:** `app/agent/reflection.py`, `frontend/src/components/FlightResults.tsx`, `tests/test_cheapest.py`

---

## ADR-021 — Daily Claude budget shared through PostgreSQL

**Status:** Accepted

**Context:** The public demo runs on serverless functions with a real Anthropic key. Per-conversation agent budgets don't stop many conversations from adding up, and in-memory counters aren't shared between function instances.

**Decision:** Every Claude call adds its estimated cost to today's row in `llm_daily_spend` (an atomic upsert). Before each call, `create_message()` compares today's total with `DAILY_LLM_BUDGET_USD`; once it is reached, no call is made, the built-in rules answer, and the reply says why (`limited_reason: "daily_budget"`). `0` disables the cap for local work.

**Consequences:**

- Demo cost is bounded per day, whatever the traffic
- One small read per Claude call
- Soft limit: calls already in flight can go a few cents over
- If the ledger can't be read, Claude stays available (fail open), so a database hiccup doesn't take the demo down

**References:** `app/core/spend.py`, `app/core/claude.py`, `migrations/versions/0003_llm_daily_spend.py`, `tests/test_spend_cap.py`

---

## Deferred / out of scope (pilot)

| Topic | Rationale |
|-------|-----------|
| Redis-backed ephemeral controls | PostgreSQL is authoritative; rate limits and circuit-breaker state remain process-local |
| OAuth / external identity provider | HttpOnly session auth and ownership are implemented, but provisioning remains a single demo account |
| Autonomous WRITE after risk scoring | Explicit HITL chosen for trust and auditability (ADR-005) |
| Multi-agent planner swarm | Single planner + workers meets scope and eval stability |
| Coverage outside Europe | Kept to one curated region until the airport table and fares are extended (ADR-014) |

---

## Related docs

- [architecture.md](architecture.md) — system structure and diagrams
- [guardrails.md](guardrails.md) — guard chain detail
- [threat-model.md](threat-model.md) — threats and mitigations
- [../ENGINEERING_LOG.md](../ENGINEERING_LOG.md) — implementation history
