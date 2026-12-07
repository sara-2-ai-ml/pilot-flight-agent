# Security guardrails

This document describes the guard chain enforced at the API boundary. Security runs
**before** the agent loop (`run_chat`) and **after** it on every user-facing response,
not only inside LLM prompts or tool wrappers.

## Request flow

```mermaid
flowchart TD
    Client[Client] --> Trace[TraceMiddleware]
    Trace --> IPRate[RateLimitMiddleware per IP]
    IPRate --> Auth[HttpOnly session authentication]
    Auth --> Owner[Conversation / trip ownership]
    Owner --> Handler[API handler]
    Handler --> Inbound[Inbound guard chain]
    Inbound --> Agent[run_chat agent loop]
    Agent --> Outbound[Outbound guard chain]
    Outbound --> Response[HTTP response]
    Handler --> Logs[Structured logs with PII redaction]
```

## Inbound chain

| Step | Where | Module | Config |
|------|-------|--------|--------|
| Per-IP rate limit | Middleware | `app/core/middleware.py` | `RATE_LIMIT_*` |
| Session authentication | Protected API endpoints | `app/api/auth.py`, `app/auth/store.py` | `AUTH_*` |
| Conversation ownership | Chat, history, approvals, checkout | `app/api/ownership.py` | authenticated `user_id` |
| Input validation | `POST /chat`, `POST /chat/stream` | `app/guardrails/input_guard.py` | `MIN/MAX_USER_MESSAGE_LENGTH` |
| Prompt injection | `POST /chat`, `POST /chat/stream` | `app/guardrails/input_guard.py` | `PROMPT_INJECTION_*` |
| Per-conversation rate limit | `/chat`, `/chat/stream`, `/approvals/*` | `app/guardrails/rate_limit.py` | `RATE_LIMIT_CONVERSATION_REQUESTS` |

Orchestration lives in `app/guardrails/chain.py`:

- `run_inbound_chat_guards()` — steps 2–4 for chat (step 1 already ran in middleware)
- `run_inbound_approval_guards()` — conversation rate limit for confirm/cancel

Failures:

- Invalid or suspicious input → **400**
- Missing, invalid, or expired session → **401**
- Missing or foreign conversation/trip → **404** (same response prevents enumeration)
- Rate limit exceeded → **429** with `Retry-After`

## Authentication and ownership

- Passwords use scrypt hashes; plaintext passwords are never stored.
- Only a SHA-256 digest of each random session token is stored in PostgreSQL.
- The browser receives the raw token only in an HttpOnly, SameSite cookie; production HTTPS sets `AUTH_COOKIE_SECURE=true`.
- Failed logins are throttled in process; multi-instance production requires a shared limiter.
- Every endpoint accepting a `conversation_id` calls `authorize_conversation()` before reading or mutating state.
- Confirmed trips inherit the conversation owner; another user cannot read, confirm, checkout, delete, or cancel them.

## Outbound chain

Applied via `run_outbound_guards()` in `app/guardrails/chain.py` (delegates to
`safe_user_message()`):

| Step | Module | Config |
|------|--------|--------|
| Output guard | `app/guardrails/output_guard.py` | `OUTPUT_GUARD_ENABLED` |
| PII redaction | `app/guardrails/pii.py` | `PII_REDACTION_ENABLED` |

`POST /chat/stream` sends only progress stages while the turn runs; the reply itself arrives in one `done` event **after** the outbound chain, never as raw model tokens. Streaming tokens would let unchecked text reach the browser.

## Human-in-the-loop

Write tools (`create_booking`) are gated separately:

- Permission check — `app/guardrails/permissions.py`
- Approval queue — `app/guardrails/approval.py`
- Confirm/cancel — `app/agent/approval_flow.py`

READ tools execute immediately; WRITE tools pause until the user confirms.

## Direct `run_chat()` calls

Unit and integration tests may call `run_chat()` directly without inbound guards.
Production traffic must always go through the API handlers so authentication,
ownership, and inbound/outbound guards run in the correct order.
