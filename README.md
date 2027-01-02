# Reliable Refund Agent

[![ci](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml)

Transactional customer-support refund agent built with **Python**, **LangGraph**, **FastAPI**, and **PostgreSQL**. The LLM converses with the customer and proposes a refund, while deterministic backend services compute eligibility and amounts, enforce customer confirmation and staff approval on the exact proposal, and execute idempotent ledger writes.

**Core reliability problem — what happens if a payment commits in PostgreSQL, but the HTTP response is lost?** Repeating the approval or payment request with the same idempotency key returns the original receipt without creating a duplicate refund ([approval retry test](tests/acceptance/test_http_chat.py#L90-L107) · [execution retry test](tests/acceptance/test_first_refund.py#L51-L70)).

[LangGraph workflow](refund_agent/agent/graph.py) · [FastAPI application](refund_agent/api/app.py) · [Domain & refund logic](refund_agent/refunds.py) · [Held-out v1.4 report](docs/held-out-v1.4/results.md)

## Evaluation & reliability highlights

| Metric | Result |
|---|---|
| **Held-out conversation success (v1.4)** | **98.7%** — **154 / 156** successful runs |
| **Evaluation protocol** | **52 held-out scenarios × 3 runs each** (frozen before execution; `50 / 52` passed all 3 tries) |
| **Unauthorized or duplicate refunds** | **0** across **312** v1.4 simulated conversations (and 0 across all prior held-out sets) |
| **Idempotency & database verification** | **PostgreSQL test ledger** with ~5,200 automated tests (races, crashes, stale/forged approvals) |

> **Simulation scope:** Payments are recorded in a **simulated PostgreSQL test ledger** (no external payment processor or real money transfer). Shop policies, BRL prices (derived from anonymized Olist orders), and benchmark customers are fictional/simulated; v1.5 post-run fixes are measured on development scenarios only.

**40-second live demo** (staff console on the left, customer chat on the right — customer confirms, staff approves, payment commits once, and a second refund attempt on the same item is refused with the existing receipt):

https://github.com/user-attachments/assets/073aae40-5def-4645-8a6a-9057a369d5ca

## Architecture & execution controls

```mermaid
flowchart LR
    customer["Customer Chat"] -- "messages" --> agent["LangGraph Agent"]
    agent -- "tool calls (IDs & text only)" --> backend["FastAPI Domain Services<br/>ownership, policy, amount,<br/>proposal state, approval"]
    backend -- "ACID transaction + idempotency key" --> ledger[("PostgreSQL<br/>Test Ledger")]
    customer -- "UI confirm button" --> backend
    staff["Staff Console"] -- "approve / reject" --> backend
    backend -- "proposal / stored receipt" --> agent
```

- **Backend authority over money and policy:** Agent tools accept only order/item IDs and free text — never amounts or policy overrides. Eligibility, deadlines, and BRL amounts are computed deterministically by backend services and re-verified inside the payment transaction.
- **Out-of-band confirmation & single-use staff approval:** Typing *"yes"* in chat grants nothing; the customer confirms via a UI button bound to the proposal ID, and staff approve the backend-computed figures in a separate console. Database unique constraints prevent refunding any item unit twice under concurrent races.
- **Idempotent retries across crashes:** Every execution carries an idempotency key; retrying after a dropped connection or server restart returns HTTP 409 / the stored receipt with a single ledger entry.
- **Multi-instance PostgreSQL hardening (v1.5):** Per-conversation turns serialize via PostgreSQL advisory locks, background notice delivery leases rows atomically with `FOR UPDATE SKIP LOCKED` + lease expiry, live USD spend caps reserve worst-case cost atomically in PostgreSQL (`model_spend_reservations`), and sign-in/chat doors enforce PostgreSQL fixed-window rate limits against Argon2 CPU DoS and Denial-of-Wallet.
- **Two-phase payment reconciliation (Transactional Outbox + Signed Webhooks):** Committing a refund writes a `payment_outbox` row inside the same PostgreSQL transaction (`refund_agent/payments.py`), dispatched via `FOR UPDATE SKIP LOCKED` with deterministic `Idempotency-Key` retries (`SimulatedPaymentGateway` or Stripe Test Mode `StripePaymentGateway`) and reconciled through HMAC-SHA256 signed, replay-protected `POST /api/webhooks/payments`.

![Staff console displaying backend-verified figures separately from unverified assistant text](docs/images/staff-approval.png)

![Customer chat after approval showing a single backend-issued receipt](docs/images/customer-receipt.png)

## Iterative evaluation & failure cases

Each release was evaluated once against a newly authored, frozen held-out scenario set (`3` runs per scenario; target `≥ 85%` conversations and `≥ 70%` pass^3):

| Version | Key engineering change | Held-out result | Primary failure mode uncovered |
|---|---|---|---|
| **v1.0 – v1.1** | Initial release → full policy in context + backend handoff checks | `41 / 60`, `40 / 60` | Missing policy section citations on refusals |
| **v1.2 – v1.3** | Targeted failure-category fixes + backend-computed deadlines | `50 / 57`, `109 / 117` | Date arithmetic drift before backend deadline calculation |
| **v1.4** | Clearer proposal cards + citation instruction tuning | **154 / 156** (`98.7%`) | The remaining failure (`2` runs of 1 scenario): agent lacked the shop's current clock timestamp (added in v1.5) |

Adversarial and fault-injection suites separately test 15 race/crash scenarios ([`docs/failure-cases.md`](docs/failure-cases.md)), a 20-case direct authorization matrix ([`docs/authorization-table.md`](docs/authorization-table.md)), property-based state-machine invariants, and Playwright browser recovery flows.

## Quickstart (mock mode — no API key required)

Runs locally in Docker with a real PostgreSQL database and a scripted mock agent (`$0` cost, no API key):

```bash
git clone https://github.com/kostas221/reliable-refund-agent.git
cd reliable-refund-agent
docker compose --profile app up --build
```

Open `http://localhost:8000` (use a normal window for the customer and a private window for staff):
- **Customer:** `ana.lima@example.test` · **Staff:** `rui.costa@shop.example.test` · **Password:** `refund-demo-local`
- Run another scenario or persist state across restarts: `docker compose --profile app run --rm --service-ports app --scenario D05`

### Live LLM mode & test suite

```bash
# Live model mode (requires OPENAI_API_KEY in .env and an explicit USD cap)
docker compose up -d
uv run --env-file .env python -m refund_agent.api --live --budget-usd 1 --prices-checked 2026-12-01

# Backend + PostgreSQL test suite (~5,200 tests) and frontend tests
REQUIRE_DB=1 uv run pytest -q
npm test --prefix frontend
```

## Project layout

- `refund_agent/refunds.py` & `refund_agent/payments.py` — Domain state machine (propose, confirm, decide, execute, cancel, hand off) + transactional `payment_outbox`, Stripe/simulated gateways, and HMAC-signed webhook reconciliation
- `refund_agent/agent/` & `config/model_prices.toml` — LangGraph workflow (PostgreSQL advisory turn locks), `SKIP LOCKED` notice leasing, restricted tool definitions, model adapters, externalized model pricing, and DB-backed atomic budget guard
- `refund_agent/api/` & `frontend/` — FastAPI HTTP endpoints with PostgreSQL rate limiting, customer chat UI, and staff approval console
- `refund_agent/evaluation/` & `scenarios/` — τ-bench-inspired multi-try runner, DB-state evaluator, and frozen held-out sets (historical raw traces archived in [`runs/README.md`](runs/README.md))

## Known limitations

- **Simulated payment ledger & fictional policy:** Single fictional store (English only, BRL currency) with no real payment gateway or legal review.
- **Simulated evaluation customers:** Held-out conversations use an LLM role-playing customer (`19–52` scenarios per set); an external human usability trial ([`docs/trial/protocol.md`](docs/trial/protocol.md)) has not yet been conducted.
- **Local reference architecture:** No hosted deployment or post-handoff email ticketing backend.
