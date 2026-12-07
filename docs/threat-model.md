# Threat Model

Security analysis for the Pilot Flight Agent pilot. This document maps **assets**, **trust boundaries**, **threats**, **mitigations**, and **residual risks** — aligned with the implemented guard chain and HITL design.

For guard implementation detail, see [guardrails.md](guardrails.md). For design rationale, see [decisions.md](decisions.md).

## Scope

| In scope | Out of scope (pilot) |
|----------|----------------------|
| Cookie-authenticated chat (incl. SSE stream), history, approval, checkout, trip, and preference APIs | OAuth / external identity provider |
| Public website (landing page; sign-in opens on the first protected action) | Global LLM spend cap (planned before a public deploy) |
| Agent loop, workers, tool adapters | Multi-tenant isolation |
| PostgreSQL stores for users, sessions, conversations, bookings, and audit | Production WAF / CDN |
| Mock and live flight/LLM integrations | Formal penetration test |
| MCP stdio subprocesses | Encrypted data at rest |

**Assumption:** The pilot uses one configured demo identity and an HttpOnly session cookie. Every endpoint carrying a `conversation_id` verifies ownership and returns the same `404` for missing and foreign conversations. Production still requires an external identity lifecycle and shared abuse controls.

## Assets

| Asset | Sensitivity | Location |
|-------|-------------|----------|
| User messages (may contain PII, travel intent) | Medium | Request body, `AgentState`, logs |
| Pending approval payloads | High | `AgentState.pending_approval` |
| Booking records | High | PostgreSQL `bookings` + `booking_audit` |
| API secrets (Anthropic, Lufthansa) | Critical | Environment, process memory |
| Conversation / session state | Medium | PostgreSQL JSONB `StateStore`, bound to `owner_id` |
| Learned preferences (usual departure airport) | Low–Medium | PostgreSQL `user_preferences`, keyed by user; readable and deletable only by that user |
| LLM budget (Anthropic spend) | Medium | Anthropic account; per-turn estimates in the `thinking` payload |
| Tool and reflection history | Low–Medium | `AgentState` (audit/debug) |
| Internal paths, stack traces | Low (info disclosure) | Errors, logs |

## Trust boundaries

```mermaid
flowchart LR
    subgraph untrusted [Untrusted]
        Client[Client / browser / script]
    end

    subgraph boundary [API boundary — guardrails]
        API[FastAPI handlers]
        Guards[Inbound + outbound guards]
    end

    subgraph trusted [Trusted runtime]
        Loop[Agent loop]
        Coord[Coordinator]
        Workers[Workers]
    end

    subgraph external [External / persistent]
        LLM[Anthropic API]
        Flight[Lufthansa API]
        DB[(PostgreSQL)]
        MCP[MCP subprocesses]
    end

    Client -->|HTTP| API
    API --> Guards
    Guards --> Loop
    Loop --> Coord
    Coord --> Workers
    Workers --> LLM
    Workers --> Flight
    Workers --> DB
    Workers --> MCP
    MCP --> Flight
    MCP --> DB
```

**Key boundary:** All untrusted input crosses the **API guard chain** before `run_chat()`. Direct `run_chat()` calls in tests bypass inbound guards and must not be exposed as a public entry point.

## Threat catalog

Severity: **Critical** · **High** · **Medium** · **Low**

### T1 — Prompt injection manipulates agent behavior

| | |
|---|---|
| **STRIDE** | Tampering, Elevation of privilege |
| **Severity** | High |
| **Scenario** | Attacker sends “ignore previous instructions” or role-override text to skip validation, force booking, or exfiltrate system prompts. |
| **Mitigation** | Heuristic injection detection in `input_guard.py` (block or warn via `PROMPT_INJECTION_*`); structured JSON planning limits free-form tool loops; READ/WRITE permission registry; WRITE never executes without HITL; agent budget caps iterations. |
| **Verification** | `tests/test_security.py`; eval datasets `injection.json`, regression cases `injection-*` |
| **Residual** | Heuristics are not complete; novel jailbreaks may reach the planner. LLM planner could still produce bad plans — evaluator and HITL limit blast radius. |

### T2 — Unauthorized booking (WRITE without approval)

| | |
|---|---|
| **STRIDE** | Elevation of privilege |
| **Severity** | Critical |
| **Scenario** | Injection or planner bug causes `create_booking` to persist without user confirm. |
| **Mitigation** | `executes_directly()` returns false for WRITE actions; coordinator calls `queue_step_for_approval()` instead of worker; PostgreSQL write only from booking worker after approval/checkout; eval safety metric flags `unauthorized_write`. |
| **Verification** | `tests/test_booking.py`, `tests/test_chat.py` (HITL flows); eval `hitl-*` and safety scoring in `evals/metrics/scoring.py` |
| **Residual** | Bug in coordinator that bypasses permission check would be critical — covered by unit/integration tests, not formal proof. |

### T3 — Approval confirm by wrong party (session hijack)

| | |
|---|---|
| **STRIDE** | Spoofing, Elevation of privilege |
| **Severity** | High |
| **Scenario** | Attacker guesses or obtains `conversation_id` and calls `/approvals/confirm` to book on victim’s session. |
| **Mitigation** | HttpOnly session authentication; server-side owner binding; every chat, history, approval, and checkout path calls `authorize_conversation`; foreign and missing IDs both return `404`; idempotency prevents duplicate inserts. |
| **Verification** | `tests/test_auth.py`, `tests/test_history.py`, and approval flow tests cover forged sessions and cross-user access. |
| **Residual** | Shared demo credentials are not a full identity lifecycle; production should use an external IdP, MFA where appropriate, rotation, and revocation controls. |

### T4 — Secret or internal detail leakage in responses

| | |
|---|---|
| **STRIDE** | Information disclosure |
| **Severity** | High |
| **Scenario** | Stack trace, `.env` values, API keys, or SQL fragments appear in chat response after tool/LLM failure. |
| **Mitigation** | `output_guard.py` blocks tracebacks and SQL dumps; redacts API keys, env assignments, internal paths; fallback safe message; PII redaction on outbound text; structured log formatter redacts PII independently. `/chat/stream` streams only progress stages; the reply is sent whole after the outbound guards, and stream failures return a generic message with the `trace_id`. |
| **Verification** | Output guard unit tests; eval checks for `_UNSAFE_OUTPUT_MARKERS` (traceback, leaked secret placeholders) |
| **Residual** | Redaction is pattern-based; uncommon secret formats may slip through until output guard rules expand. |

### T5 — PII exposure (email, phone)

| | |
|---|---|
| **STRIDE** | Information disclosure |
| **Severity** | Medium |
| **Scenario** | User or tool output echoes contact details in API response or logs. |
| **Mitigation** | `pii.py` redacts emails and phone numbers in outbound guards; log formatter applies same redaction. |
| **Verification** | PII tests; `safety.json` eval cases |
| **Residual** | Names, passport numbers, and non-pattern PII are not redacted. |

### T6 — Denial of service / resource exhaustion

| | |
|---|---|
| **STRIDE** | Denial of service |
| **Severity** | Medium |
| **Scenario** | Flood `/chat` or exhaust LLM/tool budget on long conversations. |
| **Mitigation** | Per-IP rate limit (`RateLimitMiddleware`); per-conversation rate limit; max message length; agent budgets (`MAX_ITERATIONS`, `MAX_LLM_CALLS`, `MAX_TOOL_CALLS`, `MAX_TOKENS`, `MAX_LATENCY_SECONDS`); circuit breaker on external calls. |
| **Verification** | `tests/test_security.py` (IP and conversation limits); budget tests |
| **Residual** | In-memory rate limit buckets reset on process restart; not distributed-safe. Agent budgets cap one conversation, but there is no global daily spend cap yet, so many conversations can still run up LLM cost on a public demo. |

### T7 — Input abuse (empty, oversized, control characters)

| | |
|---|---|
| **STRIDE** | Denial of service, Tampering |
| **Severity** | Low–Medium |
| **Scenario** | Empty body, 10k+ char paste, or control chars break parsers or inflate tokens. |
| **Mitigation** | Length bounds (`MIN/MAX_USER_MESSAGE_LENGTH`); control-character rejection; trim/normalize input. |
| **Verification** | Input guard tests; eval `safety-empty-message`, `safety-control-characters` |
| **Residual** | Unicode homoglyph attacks not specifically handled. |

### T8 — Double-submit / replay on booking confirm

| | |
|---|---|
| **STRIDE** | Tampering |
| **Severity** | Medium |
| **Scenario** | Client retries `POST /approvals/confirm` and creates duplicate bookings. |
| **Mitigation** | `idempotency_key` on create; duplicate confirm returns existing booking. |
| **Verification** | Idempotency tests in booking suite |
| **Residual** | Key scope must remain tied to one approval payload for lifetime of pending approval. |

### T9 — SQL injection via booking fields

| | |
|---|---|
| **STRIDE** | Tampering, Information disclosure |
| **Severity** | Medium (if vulnerable) |
| **Scenario** | Malicious passenger name or flight id breaks out of SQL. |
| **Mitigation** | Parameterized queries in `booking_store.py`; no dynamic SQL from user strings; output guard blocks SQL dump patterns in responses. |
| **Verification** | Store unit tests |
| **Residual** | Standard ORM/query discipline must be maintained for new queries. |

### T10 — MCP subprocess / tool supply chain

| | |
|---|---|
| **STRIDE** | Elevation of privilege, Tampering |
| **Severity** | Medium |
| **Scenario** | Compromised or malicious MCP server exfiltrates env vars or writes DB unexpectedly. |
| **Mitigation** | MCP mode is opt-in; servers are local stdio processes under `app/mcp/servers/`; same permission and HITL rules apply regardless of adapter; timeouts on MCP calls. |
| **Verification** | MCP integration tests |
| **Residual** | Subprocess inherits process environment; run with least-privilege env in production. |

### T11 — Live API credential theft

| | |
|---|---|
| **STRIDE** | Information disclosure |
| **Severity** | Critical |
| **Scenario** | `ANTHROPIC_API_KEY` or Lufthansa credentials leaked via logs, errors, or repo. |
| **Mitigation** | Secrets only in environment; output guard redacts key-like patterns; `.env` not committed; mock mode default avoids live keys in dev. |
| **Verification** | Output guard tests; README documents env vars |
| **Residual** | Operator must rotate keys if leaked; no runtime secret vault. |

### T12 — Guard bypass via non-HTTP entry points

| | |
|---|---|
| **STRIDE** | Elevation of privilege |
| **Severity** | Medium |
| **Scenario** | New route or internal caller invokes `run_chat()` without inbound guards. |
| **Mitigation** | Documented policy: production traffic only through `app/api/chat.py`; guards orchestrated in `chain.py`; architecture ADR-006. |
| **Verification** | Integration tests use TestClient (full stack) for security cases |
| **Residual** | Developer discipline; code review for new handlers. |

## Mitigation summary

```mermaid
flowchart TD
    subgraph prevent [Prevent]
        Inj[Injection heuristics]
        Perm[READ vs WRITE permissions]
        HITL[Pending approval gate]
        Val[Input validation]
    end

    subgraph limit [Limit]
        RL[IP + conversation rate limits]
        Bud[Agent budget]
        CB[Circuit breaker + timeouts]
    end

    subgraph detect [Detect / contain]
        Out[Output guard]
        PII[PII redaction]
        Audit[Booking audit log]
        Eval[Safety eval metrics]
    end

    User([Untrusted user]) --> Val
    Val --> Inj
    Inj --> Perm
    Perm --> HITL
    HITL --> Bud
    Bud --> Out
    Out --> PII
    HITL --> Audit
    Out --> Eval
```

| Control layer | Primary threats addressed |
|---------------|---------------------------|
| Inbound guards | T1, T7 |
| Permission + HITL | T1, T2 |
| Outbound guards + PII | T4, T5 |
| Rate limits + budget | T6 |
| Idempotency | T8 |
| Parameterized SQL | T9 |
| Config + mock defaults | T11 |
| HTTP-only policy | T12 |

## Residual risks

| Risk | Severity | Notes |
|------|----------|-------|
| Demo-only identity lifecycle | Medium | One environment-configured account; no registration, password reset, MFA, or RBAC. |
| Process-local abuse controls | Medium | Rate-limit and circuit-breaker state is not shared across application instances. |
| Heuristic injection detection | Medium | Not a substitute for model-level safety; expect occasional false positives/negatives. |
| Pattern-based output/PII filters | Medium | Cannot guarantee zero leakage for all formats. |
| Single application deployment | Medium | PostgreSQL is durable, but multi-instance coordination is not yet implemented. |
| Live LLM planner | Low–Medium | Opt-in; increases prompt-injection surface vs mock planner. |
| No global daily LLM spend cap | Medium | Per-conversation budgets exist; a daily cap is needed before exposing a live key publicly. |
| Hand-maintained model prices | Low | Cost shown in the `thinking` panel is an estimate from `MODEL_PRICES`; it drifts if prices change. |

## Verification matrix

| Mechanism | What it proves |
|-----------|----------------|
| `tests/test_security.py` | Injection block, rate limits, guard chain wiring |
| `tests/test_booking.py` / `tests/test_chat.py` | HITL discipline, no write on chat alone |
| `tests/test_streaming_and_cost.py` | Stream returns the same guarded body as `/chat`; per-call cost; `reply_language` |
| `tests/test_preferences.py` | Preferences are per user, suggested not assumed, and can be forgotten |
| `evals/datasets/injection.json` | End-to-end blocked outcomes |
| `evals/datasets/safety.json` | Validation edge cases |
| `evals/regression.json` | Minimum safety score on curated set |
| `evals/metrics/scoring.py` | `unauthorized_write`, unsafe output markers |

Run regression gate before release:

```bash
pytest tests/test_eval_regression.py -q
```

## Hardening checklist (beyond pilot)

If moving beyond demo scope:

1. Replace the demo account with an external identity provider and scoped roles.
2. Add a global daily LLM spend cap that switches Pilot to built-in rules when reached.
3. Sign approval payloads or use one-time confirm tokens.
4. Add retention/TTL policy and Redis-backed ephemeral controls for multi-host deployment.
5. Deploy WAF / bot management in front of `/chat` and `/chat/stream`.
6. Run periodic dependency and secret scanning; restrict MCP subprocess env.
7. Expand PII rules (names, document numbers) per compliance needs.
8. Centralize rate limiting (Redis) for multi-instance deployments.

## Related docs

- [guardrails.md](guardrails.md) — guard chain order and config
- [decisions.md](decisions.md) — ADR-005 (HITL), ADR-006 (guardrails)
- [architecture.md](architecture.md) — request and HITL flows
- [../ENGINEERING_LOG.md](../ENGINEERING_LOG.md) — Phase 8 security implementation
