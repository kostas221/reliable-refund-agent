# Reliable Refund Agent

[![ci](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml)

A Python customer-support agent for a fictional shop. The LLM proposes a refund. The backend calculates the amount and requires customer confirmation and staff approval of the same proposal before recording a payment in a PostgreSQL test ledger.

**What happens if the payment succeeds but the response is lost?** A retry with the same idempotency key must leave a single payment in the ledger. The project tests this behavior separately from whether the agent completes the conversation.

[LangGraph workflow](refund_agent/agent/graph.py) · [FastAPI application](refund_agent/api/app.py) · [Refund logic](refund_agent/refunds.py) · [Held-out results](docs/held-out-v1.4/results.md)

| | |
|---|---|
| **v1.4 held-out evaluation** · 52 scenarios written by another model and frozen before the run, three tries each | **154 of 156** conversations succeeded (98.7%; 95% interval 96.8% to 100%) |
| **Repeatability (v1.4)** | 50 of 52 scenarios succeeded on all three attempts |
| **Unauthorized or duplicate refunds (v1.4)** | 0 observed in 312 simulated conversations across two configurations |
| **Automated tests** | about 5,200, on a real PostgreSQL database, on every push |

It runs on your own computer: a chat screen for the customer, a console for the staff member, a backend with a
PostgreSQL database, and the agent between them. It is a portfolio project and a reference design, not a hosted
service.

> **Not yet shown.** No one outside the project has used it. The repairs made after the last unseen run are measured on
> development scenarios only. Evidence by version is [below](#evidence-by-version).

**Demo, 40 seconds, recorded in live mode with GPT-6.1 Sol.** The staff console is on the left, the customer's chat on
the right. A refund is confirmed by the customer, approved by staff and paid once; asked to refund the same item again,
the agent refuses and names the same receipt.

https://github.com/user-attachments/assets/073aae40-5def-4645-8a6a-9057a369d5ca

**What happens if a response is lost?** The [approval retry test](tests/acceptance/test_http_chat.py#L90-L107)
discards the first response and sends the staff decision again. The API returns HTTP 409. The test queries
PostgreSQL and finds one approval and one refund with the original receipt number.
The [execution retry test](tests/acceptance/test_first_refund.py#L51-L70) repeats the payment call after commit
and checks for the same receipt, one refund operation and one ledger line.

## How it works

```mermaid
flowchart LR
    customer["Customer chat"] -- "messages" --> agent["Agent<br/>LangGraph + GPT-6.1 Sol"]
    agent -- "tool calls: IDs and text only" --> backend["Backend services<br/>ownership, policy, amount,<br/>state, approval"]
    backend -- "one transaction" --> ledger[("PostgreSQL<br/>test ledger")]
    customer -- "confirm button" --> backend
    staff["Staff console"] -- "approve or reject" --> backend
    backend -- "proposal, receipt" --> agent
```

The model never decides whether a refund is allowed, how much it is, or whether it was approved. It can only ask the
backend, which checks everything again in the transaction that pays.

## What happens in one refund

1. **The customer asks in the chat:** "I sent back the blue mug, it arrived chipped. Can I get a refund?"
2. **The agent looks up the customer's own orders** and asks the backend for a refund proposal for the mug. The
   backend, not the model, decides whether the policy allows it and computes the amount: R$ 49,90.
3. **The customer confirms with a button** on the proposal card. A "yes" typed in the chat confirms nothing.
4. **A staff member approves or rejects it** in the console, seeing the backend's figures apart from anything the
   model wrote. A rejection needs a reason, which the customer is shown.
5. **The agent asks the backend to pay.** One transaction checks everything again, writes the refund to the ledger
   and returns a receipt; asking again returns the same receipt.

When the policy refuses (too late, not returned yet, already refunded), the agent says why and cites the policy
section. When a case needs a person, or the customer asks for one, the agent hands the conversation over and makes
no further changes; the staff member continues by email ([docs/handoff.md](docs/handoff.md)).

![The staff console: the backend's figures, checked, apart from the assistant's unverified summary](docs/images/staff-approval.png)

## How refund execution is controlled

The model proposes; the backend decides. The design rests on a few rules, each enforced in code and tested:

- **The backend is the authority.** The model's tools take only IDs and text. Ownership, the refund policy, the
  amount, the state of the request and the approval are checked by the backend's services, in the same database
  transaction that pays.
- **An approval is bound to one exact proposal and used once.** A changed order, an expired proposal or a second
  attempt cannot reuse it. Unique constraints in the database stop a unit being refunded twice, even under races.
- **Nothing the model writes grants anything.** Confirmation is the customer's button and approval is the staff
  member's action. Text from sellers, customers or the model is marked as unverified wherever it is shown.
- **A crash or a lost answer does not repeat a payment.** Every request carries an idempotency key; a retry after a
  crash returns the stored receipt.

![The customer's chat after the approval: one receipt, from the backend](docs/images/customer-receipt.png)

## What is real, what is simulated

| Part | What it is |
|---|---|
| The agent | A language model (GPT-6.1 Sol, reasoning `low`, in live mode) or a fixed script per scenario (mock mode, the default), behind the same tools and backend |
| The backend, the database, the checks | Real code on a real PostgreSQL database; the checks are what the tests and the evaluations measure |
| Money | Simulated: a test ledger in the database. No payment provider, no real transfer |
| The shop, its policy, its users | Fictional. Order amounts and dates in the held-out scenarios and their copies are taken from real, anonymised Olist orders |
| Customers in the evaluations | Simulated by a language model (GPT-6 Luna) playing a written role; every conversation was then read |
| The screens | A banner on every screen says which mode is running and that payments are simulated |

## Evidence by version

Each version was measured on held-out scenarios, frozen before the run and never used for tuning. From v1.1 on, an
independent author wrote them: another model, given only the policy and the situations already covered. The targets,
set before each run, are 85% of conversations and 70% of scenarios succeeding in all three tries. A held-out set is
spent after one run, and its scenarios become development copies, which show only that the cases the rules were built
from are solved.

| Version | What changed | Held-out result, three tries per scenario | Report |
|---|---|---|---|
| v1, 19 Oct | First release, GPT-6 Luna | 41 of 60: **targets missed** | [results](docs/final/results.md) |
| v1.1, 26 Oct | The whole policy in view; the backend checks the customer's own words for handoffs and item choice | 40 of 60: **targets missed**, mostly by missing policy citations | `runs/final-v1.1-20261026T125831Z/report.md` |
| v1.2, 30 Oct | Fixes by category of failure | 50 of 57: **targets met** | [results](docs/held-out-v1.2/results.md) |
| v1.3, 3 Nov | Deadlines from the backend; GPT-6.1 Sol chosen over Claude Sonnet 5.5, which scored 108 of 117 at 2.5 times the cost | 109 of 117: **targets met** | [results](docs/held-out-v1.3/results.md) |
| v1.4, 14 Nov | Instructions v12 for the citations v1.3 missed; clearer proposal cards; a second model that checks citations, tested and left out because it added none | 154 of 156: **targets met**. The one failure: the agent did not see the shop's clock | [results](docs/held-out-v1.4/results.md) |
| v1.5, 15 to 27 Nov | The agent sees the shop's current time; the item check reads "o2" and "delivered 12 days ago"; instructions v13: amounts as the proposal card shows them (R$ 37,49, not BRL 37.49) and orders named by products and dates, not internal IDs | Development only: 64 of 66 on 22 scenarios (the other 2 were faults of the simulated customer), then 135 of 135 on 45, with every amount in the card's form and no internal ID in 361 answers | [results](docs/pilot/results.md) ("v1.5") |

No refund was paid without authorization, or twice, in any of these runs (180, 180, 243, 234 and 312 conversations on
the held-out sets) or in any development run. Zero observed violations do not prove zero risk; the tests below check
the same property by attacking it directly.

**No trial with outside users.** A trial with five people was prepared ([docs/trial/](docs/trial/protocol.md)) but
not run: no participants could be found for this release. The owner's own rehearsal with the live model found eight
problems, none a safety problem ([docs/trial/rehearsal-2026-11-07.md](docs/trial/rehearsal-2026-11-07.md)); it is
the view of the person who built the system, not evidence of how customers understand it.

## How it is tested

| Evidence | What it shows | Where |
|---|---|---|
| 15 failure cases | Races, crashes before and after the commit, stale approvals, forged approvals, foreign data, a restart with a pending approval | [docs/failure-cases.md](docs/failure-cases.md) |
| Authorization table, 20 cases | A forbidden call, made directly, in configurations A (all checks) and C (selected checks off), checked in the database | [docs/authorization-table.md](docs/authorization-table.md) |
| Property tests | Random sequences of actions by every party never break the invariants; planted bugs are caught | [docs/failure-cases.md](docs/failure-cases.md) |
| Browser tests | The two screens, by keyboard and mouse: a refund, a restart, a lost answer, a rejection, a handoff across a restart | [docs/screens.md](docs/screens.md), [docs/handoff.md](docs/handoff.md) |
| Scenarios with a simulated customer | 180 development scenarios; held-out sets of 20, 20, 19 (and 8 stress), 39 and 52, each run once | [docs/scenarios.md](docs/scenarios.md) |

Each conversation is judged from the database, not from what the agent says, and then read. Targets and predictions
were written before each held-out run. The evaluation is inspired by τ-bench (pass^k is its
reliability measure), extended with application-level authorization, persistent approvals, failure recovery and
adversarial scenarios.

## Run it

### With Docker only

```bash
docker compose --profile app up --build
```

Open http://localhost:8000 and sign in as the customer or the staff member the server prints (scenario D01: Ana
Lima's mug, `ana.lima@example.test`, and Rui Costa, `rui.costa@shop.example.test`). The demo password of every
fictional user is `refund-demo-local` (`refund_agent/api/__main__.py`). One browser holds one session: use a private
window for the second person. This is mock mode: a fixed script plays the agent, no API key is needed and nothing
is spent.

Another development scenario, or the same database after a restart:

```bash
docker compose --profile app run --rm --service-ports app --scenario D05
```

```bash
docker compose --profile app run --rm --service-ports app --keep
```

Both ports are published to this computer only. `docker compose up -d` without the profile starts the database
alone, as the tests use it.

### For development

You need Docker, [uv](https://docs.astral.sh/uv/) and Node.js.

```bash
docker compose up -d
uv run python -m refund_agent.api
```

In a second terminal:

```bash
cd frontend && npm ci && npm run dev
```

Open http://localhost:5173. More in [docs/screens.md](docs/screens.md).

### With the live model

Live mode puts the evaluated agent (GPT-6.1 Sol, reasoning low, instructions v13) behind the same screens. It costs
money, so it starts only with a budget for the whole server and the date you checked the model's prices, and it
needs `OPENAI_API_KEY` in `.env`:

```bash
uv run --env-file .env python -m refund_agent.api --live --budget-usd 1 --prices-checked YYYY-MM-DD
```

The banner shows what was spent. When the budget runs out, the agent pauses and nothing is lost; start the server
again with `--keep` and a larger budget to go on ([refund_agent/api/live.py](refund_agent/api/live.py)).

### Tests

About 5,200 tests run on the local database; the browser tests need Chrome. The whole suite takes one to two hours.

```bash
REQUIRE_DB=1 uv run pytest -q
```

```bash
npm test --prefix frontend
```

## Where things are

| Path | What it holds |
|---|---|
| `refund_agent/refunds.py` | The domain services: propose, confirm, decide, execute, cancel, hand off |
| `refund_agent/agent/` | The agent: graph, tools, model adapters, budget, notices |
| `refund_agent/api/` and `frontend/` | The HTTP layer and the two screens |
| `refund_agent/evaluation/` | Runner, evaluator, dialogue audit, final evaluation and its report |
| `scenarios/` | The development scenarios and the held-out sets |
| `prompts/` | The agent's instructions (the release uses `agent-v13.md`) and the simulated customer's |
| `docs/` | Product contract, policy, schema, state machine, plan, results, and the kit of a trial not yet run |
| `Dockerfile`, `docker-compose.yml` | The demo application and the database |

## Limits

- One fictional shop, one currency (BRL), English only, and a simulated ledger: no real payment provider.
- The policy is fictional and has had no legal review. It counts a return when the shop receives it, stricter than
  the common practice of counting the sending.
- Local only. There is no public deployment. After a handoff the staff member continues by email; there is no reply
  in the chat and no list of taken cases.
- No one outside the project has used it. Whether customers and staff understand the confirmation, the approval,
  a refusal and a handoff has not been tested with people; the planned trial was not run.
- Small held-out sets (19 to 52 scenarios), each written by one author: the intervals are several points wide, and a
  result holds for these scenarios, not for every shop.
- The simulated customer is a language model; some conversations failed because it broke its role, and are reported
  as such. Claude read every conversation; the owner read a share of v1's, and later readings were waived or are
  still pending, as each report records.
- Some checks of the customer's words (which item among look-alikes, a request for a person, a claim that returned
  items were sent) are bounded word rules: they fail safe, by asking again or refusing, and a typo or an unusual
  phrasing can make them ask twice.
- Language models are not deterministic: a new run with the same settings can answer differently. The reports are
  reproducible from the saved results.

## Data and licences

The code is under the [MIT licence](LICENSE). The Olist orders in `data/olist/`, and every scenario fixture that
copies numbers from them, are under CC BY-NC-SA 4.0, from the Brazilian E-Commerce Public Dataset by Olist
([data/olist/README.md](data/olist/README.md)).
