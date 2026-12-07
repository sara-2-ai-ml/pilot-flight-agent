# Pilot Flight Agent

Stateful agentic flight booking with structured planning, workers, MCP, and human-in-the-loop approval.

The agent accepts English or Albanian chat messages, builds a structured plan, executes flight and booking workers, and pauses for human approval before any write to the booking store. Coverage is limited to European airports for now.

## Features

- FastAPI API with authenticated chat, streaming chat, approval, history, trip, preference, and checkout endpoints
- Agent loop with plan execution, reflection, replanning, and budget limits
- NLU + conversational prompts (Claude or mock heuristics) for natural EN/SQ chat
- Two Claude models: a fast model (Haiku 5.5) to understand messages and word replies, and a stronger one (Sonnet 5.5) to plan; prompt caching on the fixed instructions
- Europe-only coverage: 124 airports in 39 countries; towns without an airport map to the nearest one (Lushnjë → Tirana) and Pilot says so; a country asks for the city; places outside Europe get a clear answer
- Learned preference: after two searches from the same airport, Pilot offers it as the usual departure (never assumed, can be forgotten)
- Live progress over Server-Sent Events (`/chat/stream`): "Understanding… Searching flights…", while the final reply still passes the output guardrails whole
- "How Pilot thought" panel: what was understood, the plan, tools called, safety checks, and per-call time and estimated cost
- Limited mode: if Claude can't be reached, built-in rules take over and the UI says so
- Daily Claude budget (`DAILY_LLM_BUDGET_USD`): spend is tracked per UTC day in PostgreSQL across all instances; once reached, built-in rules answer until the next day
- Mock flight API and mock planner for local development (no API keys required)
- Human-in-the-loop booking approval before PostgreSQL writes
- HttpOnly-cookie login, per-user conversation ownership, and persistent chat/trip history
- Bilingual website (SQ | EN switch, remembered per browser); the public landing page needs no login, sign-in is asked for when searching
- Input/output guardrails, rate limiting, and prompt-injection detection
- MCP tool integration (`TOOLS_MODE=direct` or `TOOLS_MODE=mcp`)
- Eval suite with metrics, regression gate, and JSON/Markdown reports

## Prerequisites

- **Python 3.11+**
- **pip** and **venv**
- **PostgreSQL 16+**, or Docker Compose

Optional (only for live integrations):

- `ANTHROPIC_API_KEY` — real NLU, conversational replies, and planning (`NLU_USE_MOCK=false`, `PLANNER_USE_MOCK=false`); models are set with `ANTHROPIC_MODEL` and `ANTHROPIC_FAST_MODEL`
- Lufthansa / Aviationstack credentials — live flight data (`FLIGHT_API_USE_MOCK=false`)

## System design

**What the system does:** accepts natural-language messages (EN/SQ), extracts intent and route, checks the route is inside Europe, builds a structured plan, runs flight search, and **pauses for human approval** before any database write. Each conversation (`conversation_id`) holds full state — this is not a stateless chat API.

### 1. High-level view (containers)

```mermaid
flowchart LR
    subgraph Client
        UI["React UI\n:5173"]
    end
    subgraph Backend["Python API :8000"]
        API["FastAPI\nauth · ownership · guardrails"]
        Agent["Agent runtime"]
    end
    subgraph External
        Claude["Anthropic API\nNLU · planner · prompts"]
        Flights["Flight API\nmock / Aviationstack / Lufthansa"]
    end
    subgraph Persist
        PostgreSQL["PostgreSQL\nusers · sessions · conversations\nbookings · audit · preferences"]
    end

    UI -->|"auth · chat (+ SSE stream) · history\ntrips · approvals · checkout · preferences"| API
    API --> Agent
    API -->|"sessions · owned state · history"| PostgreSQL
    Agent -.->|"optional"| Claude
    Agent --> Flights
    Agent -->|"only after /confirm"| PostgreSQL
```

| Component | Purpose |
|-----------|---------|
| **React UI** | Bilingual landing page, chat, seat selection, approval screen — calls the API via `/api` proxy |
| **FastAPI** | HTTP, guardrails, rate limits, trace_id — no heavy business logic |
| **Agent runtime** | NLU → Europe coverage → clarification → plan → workers → reflection — core product logic |
| **State store** | Persistent PostgreSQL `AgentState` per owned `conversation_id` (plan, flights, pending approval) |
| **Anthropic** | When `*_USE_MOCK=false`: understands text and words replies (fast model), plans steps (main model) |
| **Flight API** | Returns schedules (mock or live); mock mode returns deterministic demo flights with demo fares |
| **Price questions** | "Cheapest flight" lists all flights and points out the cheapest; the customer always chooses |
| **PostgreSQL** | Users, sessions, conversations, bookings, audit records, and learned preferences; bookings are written only after approval |

---

### 2. Agent layers

```mermaid
flowchart TB
    subgraph Input["Input"]
        MSG["User message"]
        G["Guardrails"]
    end
    subgraph Understand["Understanding"]
        NLU["NLU\nintent + slots"]
        COV["Coverage\nEurope · nearest airport"]
        CONV["Conversational\nnatural prompts"]
        TD["Travel details\npax · prefs"]
    end
    subgraph Reason["Reasoning"]
        PL["Planner\nPlan JSON"]
        RP["Replanning"]
    end
    subgraph Act["Action"]
        CO["Coordinator"]
        FW["FlightWorker READ"]
        BW["BookingWorker WRITE"]
    end
    subgraph Judge["Evaluation"]
        RF["Reflection"]
        BD["Budget"]
    end

    MSG --> G --> NLU --> COV
    COV -->|outside Europe / missing info| CONV
    COV --> TD --> PL --> CO
    CO --> FW & BW --> RF
    RF -->|REPLAN| RP --> PL
    RF -->|RETRY| CO
    BD -.-> CO
```

| Layer | Module | Purpose |
|-------|--------|---------|
| **Guardrails** | `app/guardrails/` | Blocks unsafe input, rate-limits, sanitizes output |
| **NLU** | `app/agent/nlu.py` | Extracts structured slots — not customer-facing copy |
| **Coverage** | `app/agent/coverage.py`, `app/core/europe_airports.py` | Keeps routes inside Europe; maps towns to the nearest airport and says so; asks for the city when given a country |
| **Preferences** | `app/agent/preferences.py` | Learns the usual departure airport per user; offered as a suggestion, never assumed |
| **Conversational** | `app/agent/conversational_prompts.py` | Natural chat text for questions (no airport codes in copy) |
| **Travel details** | `app/agent/travel_details.py` | Before book: one-way/round-trip, passengers, preferences |
| **Planner** | `app/agent/planning.py` | Steps: search → validate → create_booking |
| **Coordinator** | `app/agent/coordinator.py` | Runs each step; WRITE → `pending_approval`, not DB |
| **Reflection** | `app/agent/reflection.py` | After each step: continue, retry, replan, ask user, fail |

---

### 3. Schema: `AgentState` (conversation state)

```mermaid
erDiagram
    AgentState ||--o| Plan : has
    AgentState ||--|| FlightSearchState : has
    AgentState ||--|| BookingState : has
    AgentState ||--o| PendingApproval : may_have
    Plan ||--|{ PlanStep : contains
    FlightSearchState ||--o{ FlightOption : results

    AgentState {
        string conversation_id
        string trace_id
        string user_message
    }
    Plan {
        string goal
        string status
        int current_step
    }
    PlanStep {
        string id
        string worker
        string action
    }
    FlightSearchState {
        string origin
        string destination
        string date
        string selected_option_id
    }
```

| Field | Purpose |
|-------|---------|
| `plan` | Current steps and status (pending / in_progress / completed) |
| `flight_search` | Route, date, results, selected flight |
| `pending_approval` | Payload for the UI — **no booking INSERT until the user confirms** |
| `pending_question` | Last question to the user (clarification / flight selection) |
| `reflection_history` | What the evaluator decided after each step |
| `tool_history` | Log of READ tool calls (search, validate) |

---

### 4. Schema: NLU → `TravelSlots`

```json
{
  "intent": "search_flights | book_flight | greeting | other",
  "origin": "TIA",
  "destination": "FRA",
  "origin_place": "Lushnjë",
  "origin_has_no_airport": true,
  "travel_date": "2027-03-15",
  "trip_type": "one_way | round_trip",
  "return_date": null,
  "passengers": 1,
  "dialogue_act": "select_flight | change_dates | change_route | cancel | ...",
  "outside_europe_place": null,
  "needs_clarification": false
}
```

| Slot | Purpose |
|------|---------|
| `intent` | Search vs book vs greeting |
| `origin` / `destination` | IATA **inside the system** — the user sees city names in chat |
| `origin_place` / `*_has_no_airport` | The town the user named, when it has no airport and the nearest one is used |
| `outside_europe_place` | A place outside Europe (e.g. "Toronto"); Pilot explains it only covers Europe |
| `dialogue_act` | What the message does in the conversation (pick a flight, change dates, cancel…) |
| `needs_clarification` | If true → loop pauses and asks via the conversational layer |

---

### 5. Schema: plan (`Plan` → workers)

```mermaid
flowchart LR
    S["search\nflight.search_flights\nREAD"] --> V["select\nflight.validate_options\nREAD"]
    V --> B["booking\nbooking.create_booking\nWRITE + HITL"]

    style B fill:#f96,stroke:#333
```

| Step | Purpose |
|------|---------|
| **search** | Call API / mock → `FlightOption` list stored in state |
| **select** | Pick an option ("LH001", "first one") |
| **booking** | **Does not write** — sets `pending_approval`, waits for `/confirm` |

**Evaluator:**

| Status | Purpose |
|--------|---------|
| `CONTINUE` | Next step |
| `ASK_USER` | Pause (flight list, unavailable pricing) |
| `RETRY` / `REPLAN` / `FAIL` | Retry / new plan / error |

---

### 6. Human-in-the-loop (database writes)

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant C as POST /chat
    participant S as AgentState
    participant A as POST /approvals/confirm
    participant D as PostgreSQL

    U->>C: Book / select LH001
    C->>S: search + validate OK
    C->>S: pending_approval = payload
    Note over D: no INSERT yet
    C-->>U: Pay and book UI
    U->>A: confirm
    A->>D: create_booking
    A->>S: clear pending_approval
```

| Endpoint | Purpose |
|----------|---------|
| `POST /auth/login` | Creates the HttpOnly session required by protected endpoints |
| `POST /chat` | New turn — READ tools only + pending approval |
| `POST /chat/stream` | Same turn as Server-Sent Events: `status` events while working, then one `done` event with the `/chat` body |
| `POST /approvals/confirm` | Confirms and executes an owned pending booking |
| `POST /approvals/cancel` | Clears approval, no DB write |
| `POST /checkout/complete` | Mock payment form followed by the same approved booking execution |

---

### 7. Chat turn (one message)

```mermaid
sequenceDiagram
    participant U as User
    participant L as run_chat
    participant N as NLU
    participant C as Conversational
    participant P as Planner
    participant W as Workers
    participant E as Evaluator

    U->>L: message
    L->>N: extract_travel_slots()
    alt missing route / date
        L->>C: natural prompt
        L-->>U: pause
    else ready
        L->>P: ensure_plan()
        loop until pause
            L->>W: execute step
            W-->>L: result
            L->>E: CONTINUE / ASK_USER / ...
        end
        L-->>U: flights / approval / reply
    end
```

---

### 8. Modes (dev vs prod)

| Setting | Offline/default | Optional live mode |
|---------|-----------------|--------------------|
| `NLU_USE_MOCK` | Regex + city lists | Claude NLU and replies (`ANTHROPIC_FAST_MODEL`, Haiku 5.5) |
| `PLANNER_USE_MOCK` | Mock plan | Claude plan JSON (`ANTHROPIC_MODEL`, Sonnet 5.5) |
| `FLIGHT_API_USE_MOCK` | 3 mock LH flights with demo fares | Aviationstack / Lufthansa |
| `TOOLS_MODE` | `direct` | `mcp` over stdio |

Values in `.env` take precedence over shell env for `NLU_USE_MOCK` / `PLANNER_USE_MOCK`.

If Claude can't be reached during a turn (no key, outage, retired model), that step falls back to the built-in rules. The reply carries `thinking.mode = "limited"` and the UI shows "Limited mode · built-in rules".

---

Further reading: [docs/architecture.md](docs/architecture.md) · [docs/guardrails.md](docs/guardrails.md) · [docs/threat-model.md](docs/threat-model.md)

## Quick start

From an empty checkout to a working local server in a few minutes:

```bash
# 1. Create and activate a virtual environment
python -m venv .venv

# Windows
.\.venv\Scripts\activate

# macOS / Linux
# source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
copy .env.example .env        # Windows
# cp .env.example .env        # macOS / Linux

# In .env, set:
# DATABASE_URL       -> application PostgreSQL database
# TEST_DATABASE_URL  -> separate database whose name contains "test"
# AUTH_USERNAME / AUTH_PASSWORD -> pilot login

# 4. Run the API
python -m app.main
```

The server starts at [http://localhost:8000](http://localhost:8000).

Verify it is running:

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

## Docker

Run the API in a container (mock planner + mock flights, no API keys):

```bash
docker compose up --build
```

Verify health from the host:

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

Stop the stack:

```bash
docker compose down
```

Notes:

- Docker Compose starts PostgreSQL 16 and persists it in the named `pg-data` volume.
- Users, sessions, conversations, bookings, and audit records share one migrated PostgreSQL schema.
- Override settings via environment variables in `docker-compose.yml` or a local `.env` file (e.g. `TOOLS_MODE=mcp`).
- For MCP mode in Docker, `MCP_PYTHON_EXECUTABLE=/usr/local/bin/python` is set in the image.

## Deploy to Vercel

Pilot runs as two Vercel projects from the same GitHub repository, plus a Neon PostgreSQL database:

| Project | Root Directory | Framework preset | What it serves |
|---------|----------------|------------------|----------------|
| `pilot-flight-agent-api` | `./` (repo root) | FastAPI | The API (`app/main.py`), one Vercel Function; settings in `vercel.json` |
| `pilot-flight-agent` | `frontend` | Vite | The website; `frontend/vercel.json` rewrites `/api/*` to the API project |

The browser only ever talks to the website's domain, and Vercel forwards `/api/*` to the API. The login cookie therefore stays first-party, and no CORS setup is needed.

1. **API project:** Vercel → Add New → Project → import the repo; keep Root Directory `./`; framework FastAPI; name it `pilot-flight-agent-api`.
2. **Database:** in the API project, open Storage → create a Neon Postgres database and connect it. `DATABASE_URL` is added automatically. Tables are created by the migrations on the first request.
3. **API environment variables:**

   | Variable | Value |
   |----------|-------|
   | `AUTH_USERNAME` / `AUTH_PASSWORD` | the demo login |
   | `AUTH_COOKIE_SECURE` | `true` |
   | `ANTHROPIC_API_KEY` | your key |
   | `NLU_USE_MOCK` / `PLANNER_USE_MOCK` | `false` |
   | `DAILY_LLM_BUDGET_USD` | e.g. `1` |

   Then redeploy, and check `https://pilot-flight-agent-api.vercel.app/health`.
4. **Website project:** import the same repo again; Root Directory `frontend`; framework Vite; name it `pilot-flight-agent`. If Vercel gives the API project a different domain, change the `destination` in `frontend/vercel.json`.

## Frontend

React UI with a public landing page, booking form, agent chat, flight selection, approval details,
seat picker, multi-traveler mock checkout, persistent conversation history, and trips.

- **Login only when needed:** anyone can look around; the sign-in card opens when they search or chat, and the action continues after sign-in.
- **SQ | EN switch:** the whole website switches language; the choice is remembered, and Albanian browsers start in Albanian. Messages the website writes itself (search form, quick replies) are sent with `reply_language`, so Pilot answers in the chosen language. Typed messages are answered in the language they were written in.
- **Live status:** the chat shows what Pilot is doing ("Searching flights…") with a timer, using `/chat/stream`.
- **"How Pilot thought":** a panel under each reply with the understood trip, plan, tools, safety checks, and per-call time and estimated cost.
- **Memory:** the history drawer shows the learned usual departure airport, with a Forget button.

```bash
# Terminal 1 — API
python -m app.main

# Terminal 2 — UI (http://localhost:5173)
cd frontend
npm install
npm run dev
```

The UI proxies `/api` to the backend via Vite. Set `CORS_ORIGINS` in `.env` if you call the API directly from the browser.

## Configuration

Copy `.env.example` to `.env` and adjust as needed. Important defaults for local dev:

| Variable | Default | Purpose |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | empty | Needed only when a `*_USE_MOCK` flag is `false` |
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Planning model |
| `ANTHROPIC_FAST_MODEL` | `claude-haiku-5-5` | Understanding and reply wording (falls back to `ANTHROPIC_MODEL` if unavailable) |
| `NLU_USE_MOCK` | `true` | Heuristic NLU (no Anthropic key); `false` = Claude NLU + conversational prompts |
| `PLANNER_USE_MOCK` | `true` | Use built-in planner (no Anthropic key) |
| `FLIGHT_API_USE_MOCK` | `true` | Use mock flight search results |
| `TOOLS_MODE` | `direct` | Call tools in-process (`mcp` for MCP servers) |
| `DATABASE_URL` | required | PostgreSQL database for the running application |
| `TEST_DATABASE_URL` | required for tests | Separate disposable PostgreSQL database whose name contains `test` |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | required when auth is enabled | Shared pilot login; the stored password is hashed |
| `RATE_LIMIT_ENABLED` | `true` | Per-IP and per-conversation limits |
| `DAILY_LLM_BUDGET_USD` | `0` (no cap) | Daily Claude budget in USD; when reached, Pilot uses built-in rules until the next UTC day |
| `DEBUG` | `false` | Set `true` to expose the detailed cost debug payload in `/chat` responses (the `thinking` panel always shows per-call estimates) |

See `.env.example` for the full list of guardrail, reliability, and budget settings.

## Run the API

```bash
# Development (uses HOST/PORT/DEBUG from .env)
python -m app.main

# Or with uvicorn directly
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive docs: [http://localhost:8000/docs](http://localhost:8000/docs)

## Example requests

Authenticate first and save the HttpOnly session cookie:

```bash
curl -c pilot.cookies -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"YOUR_USERNAME","password":"YOUR_PASSWORD"}'
```

Search flights (mock mode returns TIA → FRA results):

```bash
curl -b pilot.cookies -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Find flights TIA to FRA on 2027-03-15"}'
```

The response includes `conversation_id`, `trace_id`, agent message text, `flight_options` when flights are listed, `trip`, `thinking`, and `pending_approval` when a booking needs confirmation.

Same turn with live progress (Server-Sent Events), answered in Albanian:

```bash
curl -N -b pilot.cookies -X POST http://localhost:8000/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"message":"Find flights from TIA to FCO on 2027-03-15 one-way for 1 passenger(s).","reply_language":"sq"}'
# event: status  data: {"stage": "received"}
# event: status  data: {"stage": "searching"}
# event: done    data: { ...same body as POST /chat... }
```

`reply_language` (`en` | `sq`) is optional; leave it out and Pilot answers in the language the message is written in.

Read or forget the learned usual departure airport:

```bash
curl -b pilot.cookies http://localhost:8000/me/preferences
curl -b pilot.cookies -X DELETE http://localhost:8000/me/preferences
```

Confirm a pending booking:

```bash
curl -b pilot.cookies -X POST http://localhost:8000/approvals/confirm \
  -H "Content-Type: application/json" \
  -d '{"conversation_id":"YOUR_CONVERSATION_ID","passengers":["Test Traveler"]}'
```

Cancel a pending booking:

```bash
curl -b pilot.cookies -X POST http://localhost:8000/approvals/cancel \
  -H "Content-Type: application/json" \
  -d '{"conversation_id":"YOUR_CONVERSATION_ID"}'
```

## Run tests

Set `TEST_DATABASE_URL` to a disposable PostgreSQL database whose name contains
`test`; the suite truncates its tables before every test.

Latest local verification on 2026-12-07: **800/800 tests passed**, all 22 eval
cases passed, the strict 14-case regression gate passed, and the production
TypeScript/Vite build completed successfully.

```bash
pytest
```

Run a focused subset:

```bash
pytest tests/test_chat.py tests/test_booking.py -q
```

## Run evals

Full eval suite (22 cases):

```bash
pytest tests/test_eval_runner.py tests/test_eval_metrics.py -q
```

Regression gate (14 critical cases):

```bash
pytest tests/test_eval_regression.py -q
```

Generate a Markdown + JSON eval report from Python:

```python
from evals.regression import run_regression_evals
from evals.report import write_eval_report

summary = run_regression_evals(enforce_thresholds=False)
write_eval_report(summary, "reports", stem="regression-report", run_type="regression")
```

Outputs `reports/regression-report.json` and `reports/regression-report.md`.

## Project layout

```
app/           FastAPI app, agent loop, workers, guardrails, tools
frontend/      React UI — bilingual landing, booking coupon, seat picker, chat
evals/         Datasets, runners, metrics, regression gate, reports
tests/         Unit and integration tests
docs/          Architecture, decisions, guardrails, threat model
migrations/    Alembic PostgreSQL schema migrations
```

## Documentation

- [ENGINEERING_LOG.md](ENGINEERING_LOG.md) — incremental build log
- [docs/architecture.md](docs/architecture.md) — system design
- [docs/decisions.md](docs/decisions.md) — architecture decision records
- [docs/guardrails.md](docs/guardrails.md) — security guard chain
- [docs/threat-model.md](docs/threat-model.md) — threat model

## License

Internal / portfolio project — add a license if you publish the repository.
