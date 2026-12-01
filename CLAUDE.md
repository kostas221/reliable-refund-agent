# Reliable Refund Agent

A customer-support agent that proposes refunds, obtains customer confirmation and staff approval, and executes
each authorized operation at most once. Evaluated through database state, event history, simulated customers and
controlled failure tests. Portfolio project #3 (Junior Applied AI / GenAI Engineer), after a RAG project and
Agent Action Guard.

The plan is **frozen**: `docs/plan.md` (version 4, in Greek, 2026-10-09). Read it before any design or code work.
It changes only because of running code, a failed test, a measured cost or real feedback, and every change is
logged with its date at the end of `docs/plan.md`. No new planning rounds.

## How to work with this user

- Answer in plain Greek, no jargon without a short explanation. Give a recommendation, not a menu.
- Code, docs, README, commit messages: English.
- Commits and pull requests WITHOUT any Claude attribution (no "Co-Authored-By: Claude", no "Generated with
  Claude Code"). Commit or push only when the user asks.
- The user runs every command that costs money (any call to a model API with the real key) in Git Bash (MINGW64)
  on Windows. Give the exact command, one per ```bash block, never PowerShell syntax. Claude writes code and runs
  free checks only.
- `.env` holds API keys: never print, read or echo it; only check that a key is present.
- Narrate each design decision while building (what and why), so the user can object. Tie every step to what it
  proves; the user gets discouraged by long work without a visible result.
- Before any paid run: zero-cost checks first (mock model end to end, read one logged prompt in full),
  predictions and the question written down before the run, a budget cap in the runner.
- Every result states its denominators, uncertainty and limits. Negative results are reported, not hidden.
- Windows console is cp1253: console output in ASCII (emoji crash it).
- Two roles (the user's request, 2026-10-19). Documentation (README, `docs/`, module docstrings that explain a
  design) is written as a professional technical writer would: for a named reader, the point first, one term per
  concept, structure by what the reader needs to do or check, examples, and dated history kept in change logs and
  results rather than in reference text. Ideas, design, implementation and code are done as a senior AI engineer
  would: evidence over assumption, measured trade-offs, the simplest design that holds, tests that fail without the
  fix.

## Rules from the plan (short; details in docs/plan.md)

- v1 scope (§2): one refund flow, English only, staff approval for every refund, one fictional shop and currency,
  local PostgreSQL with a test ledger, customer chat + staff console, Docker + mock mode + video. A new feature
  needs another one moved out of v1 (scope rule, §15).
- The backend is the authority (§5-6): LangGraph keeps the conversation, tool results, pending IDs and routing,
  and grants nothing. Nodes call domain services; services check actor/session, ownership, policy, amount, state
  transition, approval bound to the exact immutable proposal, and execute in one transaction. Idempotency key AND
  the shared refundable balance checked in the same transaction. At most one committed operation per approval;
  retry returns the same receipt.
- The 15 failure cases (§13) and the "authorization and tool-integrity checks" table (§10.4, about 15 cases,
  checked in the database, configurations A and C) are deliverables, written with the backend, not at the end.
- Models (§9, as changed in the plan change log): the product's agent is GPT-6.1 Sol `low` (2026-11-01; the plan
  first chose GPT-6 Luna by cost per correctly resolved case), the simulated customer GPT-6 Luna `low` with a dialogue
  audit. Every model sits behind a ModelAdapter (OpenAI Responses API; an Anthropic adapter for the Sonnet comparison).
- Evaluation (§10-11): development scenarios (D01-D180) and held-out sets from an independent author, each frozen
  before its one run and never used for tuning; pass^3 = share of scenarios that succeed in all three tries; paired
  bootstrap per scenario; predictions, quality targets and the decision rule written before the run.

## Now

The current state, what is open, and where the evidence is. Keep this section under about 30 lines: dated history
goes to the change log at the end of `docs/plan.md` and to the results files, never here (the owner's decision,
2026-12-01; the earlier long text is in git history).

**Released and public:** `github.com/kostas221/reliable-refund-agent`, MIT for the code (the data stays CC BY-NC-SA
4.0), CI on every push. Latest pushed: `7aab8680` (2026-11-28); CI green, 5,266 tests on PostgreSQL (browser tests
included) and 79 screen tests.

**The product as released**
- Agent: GPT-6.1 Sol at reasoning `low` (the owner's choice, 2026-11-01), instructions `prompts/agent-v13.md`
  (2026-11-27). The simulated customer of every evaluation: GPT-6 Luna `low`.
- The citation check (`refund_agent/agent/checker.py`) is not in the product: on v1.4's unseen set it completed no
  citation (`docs/held-out-v1.4/results.md`). It stays in the code, off by default (the pilot's `--citation-check`).
- Mock mode is the default. Live mode: `python -m refund_agent.api --live --budget-usd X --prices-checked DATE`, and
  the owner starts every paid session. Docker: `docker compose --profile app up --build` (mock, http://localhost:8000).
- The README carries the evidence table by version and a 40-second demo video (recorded on 2026-11-28 in live mode; a
  GitHub attachment, not a file in the repository).

**Where the evidence is**
- Unseen sets, each frozen before its one run and spent after: v1 `docs/final/`, v1.1 `docs/held-out-v1.1/`, v1.2
  `docs/held-out-v1.2/`, v1.3 (Sol against Sonnet) `docs/held-out-v1.3/`, v1.4 `docs/held-out-v1.4/` (154 of 156 with
  instructions v12). A spent set is never used for tuning; its copies are development scenarios (D11-D30, D43-D180).
- Development runs, each with predictions written first: `docs/pilot/predictions.md` and `docs/pilot/results.md`
  (latest: "v1.5, instructions v13", 135 of 135 on 45 scenarios). Claude reads every conversation of a development
  run; the owner reads what Claude fails or notes.
- Every decision, deviation and run, dated, in Greek: the change log at the end of `docs/plan.md`.

**Open**
- The clean-clone check of the Docker quickstart (not yet done; a clone is 885 MB, 878 of it `runs/`).
- The LinkedIn post (a draft was given on 2026-11-27; the owner posts it).
- Recorded, not repaired (`docs/pilot/results.md`, "v1.5, instructions v13"): an apology for a fact line (D35),
  `exceptions` cited unasked (20 of 135 conversations), a premature card in D13's pattern.
- After the release: a new unseen set would measure v13 (the unseen result is v1.4's, with v12); a hosted demo with a
  password and a budget for 3 to 5 outside people (no outside user yet: the five-person trial was not run,
  2026-11-08); MCP later.
- The owner's readings in the `user-review/` folders of several runs are pending; Claude shows its verdicts only after.

## Environment

- Windows 11, Git Bash. Python with uv (as in Agent Action Guard); ruff, line length 120.
- Data: an Olist subset (Kaggle, "brazilian-ecommerce"), downloaded by the user; raw data stays out of git
  (`data/raw/`), with provenance and checksum. Mock mode must work with fully synthetic fixtures.
- Related project: `C:\Users\zosim\agent-action-guard` (approval gate bound to the exact call and used once, run
  manifests, metrics with intervals). Reuse ideas and code from it, but never edit it from here; it is being
  finished (release 0.3) in another session and its benchmark runs use the same OpenAI account.
