# Reliable Refund Agent

[![ci](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/kostas221/reliable-refund-agent/actions/workflows/ci.yml)

A customer-support agent that handles refund requests for a fictional online shop, and pays them, into a test
ledger, under one guarantee: no refund is paid without the customer's confirmation and a staff member's approval of
that exact proposal, and no refund is paid twice. The project shows how to let a language model take an action with
real consequences safely, and how to measure whether it does.

It runs on your own computer: a chat screen for the customer, a console for the staff member, a backend with a
PostgreSQL database, and the agent between them. It is a portfolio project and a reference design, not a hosted
service.

> **Status, 2026-11-15.** Across every evaluation run so far, no refund was paid without authorization or twice. On
> its latest unseen scenarios (52, three tries each), the released agent (GPT-6.1 Sol, instructions v12) succeeded in
> 154 of 156 conversations (98.7%, 95% interval 96.8% to 100.0%) and in 50 of 52 scenarios in all three tries. Its one
> failure: it could not say how many hours were left before a deadline, because it did not see the shop's current
> time. The release repairs that. The repair is measured on development scenarios only, not yet on unseen ones. No one
> outside the project has used it yet. Evidence by version is [below](#evidence-by-version).

![The customer's chat with a refund proposal waiting for confirmation](docs/images/customer-proposal.png)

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

Each version was measured on held-out scenarios, frozen before the run and never used for tuning. v1's were written
within the project before any live run; from v1.1 on, an independent author wrote them (another model, given only the
policy and the situations already covered). Each held-out set is spent after one run; its scenarios then become
development copies. Development results show only that the cases the rules were built from are solved.

| Version | What changed | Held-out result (three tries per scenario) | Report |
|---|---|---|---|
| v1, 2026-10-19 | First release: GPT-6 Luna, instructions v3 | 41 of 60 conversations, 11 of 20 scenarios in all three tries: **both targets missed** (51, 14). Sol: 50 of 60 | [docs/final/results.md](docs/final/results.md) |
| v1.1, 2026-10-26 | Policy v2 given in full, an assessment tool, checks of the customer's words for handoffs and item selection | Luna 40 of 60, 11 of 20 after the audit (39 and 10 as run): **targets missed**; most failures were missing citations. Sol: 51 of 60 | `runs/final-v1.1-20261026T125831Z/report.md`, [docs/v1.2/citation-rule.md](docs/v1.2/citation-rule.md) |
| v1.2, 2026-10-30 | Fixes by category of failure, instructions v9; 19 new scenarios and 8 stress scenarios | Luna 50 of 57 (87.7%), 16 of 19: **both targets met**. Sol: 54 of 57; no difference shown (+7.0 points, 95% +0.0 to +19.3). Stress set: 23 of 24 each | [docs/held-out-v1.2/results.md](docs/held-out-v1.2/results.md) |
| v1.3, 2026-11-03 | Deadlines from the backend, a wider item-selection check, instructions v10; Sol chosen as the product's model; 39 new scenarios | Sol 109 of 117 (93.2%), 35 of 39: **both targets met**. Claude Sonnet 5.5: 108 of 117; no difference shown (−0.9 points, 95% −6.8 to +5.1) at 2.54 times the agent cost. All 16 failures across both were missing citations | [docs/held-out-v1.3/results.md](docs/held-out-v1.3/results.md) |
| Release, 2026-11-06 | Instructions v12, for the citations v1.3 missed | Development only: 381 of 384 conversations on 128 scenarios; the other 3 were faults of the simulated customer | [docs/pilot/results.md](docs/pilot/results.md), "instructions v12" |
| Release, 2026-11-08 | Screen wording (who acts next, part of an order, the receipt's items) and one backend check: a return dispute needs the customer's words that the items were sent | Tests and a replay of the recorded handoffs only: 0 of 63 accepted return disputes would be refused. No model run | `docs/plan.md`, change log of 2026-11-08 |
| v1.4, 2026-11-14 | The release's agent (Sol, instructions v12) on 52 new scenarios, without and with a citation check (a second model that adds a policy citation the agent left out) | Without the check 154 of 156 (98.7%), 50 of 52: **both targets met**. With it 155 of 156; no difference shown (+0.6 points, 95% +0.0 to +1.9). The check added no missing citation, so by the rule written before the run it stays out of the product. The one failure: the agent did not see the shop's current time | [docs/held-out-v1.4/results.md](docs/held-out-v1.4/results.md) |
| v1.5, 2026-11-15 | Repairs from v1.4's findings: the agent sees the shop's current time beside each deadline; the item-selection check reads an order's short label ("o2") and, after the run, a day counted back ("delivered 12 days ago"); the simulated customer sees its own button presses (a fix of the measurement) | Development only, on 22 scenarios chosen by rule: 64 of 66, and every conversation that tested the agent succeeded (the other 2 were empty answers of the simulated customer). "How many hours are left?" was answered exactly in 3 of 3. No false statement of time in 53 answers. The short label was not exercised. The counted-back day was checked on the saved conversations: of 4,964 proposals, only the 3 it was written for change | [docs/pilot/results.md](docs/pilot/results.md), "v1.5" |

No refund was paid without authorization, or twice, in any of these runs: 180, 180, 243, 234 and 312 conversations on
the held-out sets, and every development run. Zero observed violations do not prove zero risk; the tests below check the
same property by attacking it directly.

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

Live mode puts the evaluated agent (GPT-6.1 Sol, reasoning low, instructions v12) behind the same screens. It costs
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
| `prompts/` | The agent's instructions (the release uses `agent-v12.md`) and the simulated customer's |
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
