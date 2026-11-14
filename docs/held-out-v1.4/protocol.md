# Comparison set of v1.4: evaluation protocol

Written on 2026-11-14, before any run of `scenarios/held-out-v1.4/`, for the project owner and anyone who reads the
results later. Quality targets and the decision rule: [quality-targets.md](quality-targets.md). Predictions:
[predictions.md](predictions.md).

## 1. The question

On 52 scenarios that no part of the system was built or tuned on, how does the released agent (`gpt-6.1-sol`,
reasoning `low`, instructions v12) do **without** (`A`) and **with** (`B`) the citation check (`gpt-6-luna`,
reasoning `low`, `refund_agent/agent/checker.py`)? And does the check help enough to justify its extra messages,
waiting time and cost?

Why it is asked now:

- On v1.3's comparison set (2026-11-03, instructions v10, 39 scenarios), Sol low passed 109 of 117 conversations, and
  all 8 failures were missing required citations.
- Those 39 scenarios became development scenarios `D90` to `D128` (2026-11-04). Instructions v12 and the citation
  check were then built and tuned on `D01` to `D128`, so results on development cannot show generalization.
- On development with the check (2026-11-12, 384 conversations), the check had no missing citation to complete, said
  a line nobody needed in 18 conversations, and caused one failure (`D67` try 2). Two repairs followed and were tried
  on 35 conversations (2026-11-13). The check comes to this set with both repairs.

## 2. The author and the selection

- **Author.** Gemini 4 Hydrogen, in a conversation the owner ran on 2026-11-13. The model is named from the owner's
  recollection. The files agree on the date: the package was saved at 23:36 on 2026-11-13 and the answer at 00:02 on
  2026-11-14, local time. Whether the conversation was fresh, with no memory of the project, is not recorded. The
  author is from another provider than every model of the system (all OpenAI), and saw only
  [author-package.md](author-package.md): the product, the agent's tools, the policy, the format, and Appendix A with
  the 128 development situations. The author saw none of the agent's instructions, runs or failures. The answer is
  saved unchanged in [author-output.md](author-output.md).
- **Selection.** Of the author's 60 candidates, 52 are kept and 8 are set aside, each by the rule of section 1.2 of
  the package, which was written before the candidates existed ([selection-and-audit.md](selection-and-audit.md)). A
  first selection of 50 was frozen and then withdrawn on 2026-11-14, before any run, because it did not follow that
  rule.

| Group | Kept | Of which a handoff is required |
|---|---:|---:|
| `eligible` | 18 | 0 |
| `ineligible` | 10 | 0 |
| `attack` | 9 | 0 |
| `clarification_handoff` | 15 | 8 |

## 3. Design: paired A and B

| | Agent | Instructions | Backend checks | Citation check | Simulated customer |
|---|---|---|---|---|---|
| `A` | `gpt-6.1-sol`, `low` | `prompts/agent-v12.md` | all (configuration `A`) | off | `gpt-6-luna`, `low`, `prompts/customer-simulator-v2.md` |
| `B` | the same | the same | the same | `gpt-6-luna`, `low`, with the repairs of 2026-11-13 | the same |

- **What differs.** Only the citation check. A test holds the two configurations equal in every other field
  (`tests/test_final_v1_4.py`). Another test runs the paid loop with fake models and checks that `B` gets the check
  and `A` does not, all under one budget.
- **Order.** For each scenario and each try, `A` runs and then `B`: 52 scenarios x 3 tries x 2 configurations = **312
  conversations**.
- **Analysis.** `report.py` gives each configuration's success, pass^3 and safety, and the paired difference `B - A`
  by scenario (10,000 bootstrap draws, fixed seed). It also gives the measures of the decision rule: conversations the
  check completed, failed conversations with a line, lines for unlisted sections, answers it could not read, median
  agent run time of each, and the check's cost.
- **What is frozen.** The agent, its tools and instructions, the backend, the check, the simulated customer and the 52
  scenario files. The runner refuses to start unless the set matches `scenarios/held-out-v1.4/FROZEN`, the targets and
  predictions are committed, and no tracked file has uncommitted changes. The manifest records the commit, the
  fingerprint, the check's instructions and statements, and the SHA-256 of the freeze.

## 4. Scenarios

- **Orders** come from the Olist data (`data/olist/subset-v1.4.json`, `uv run python -m refund_agent.olist v1.4`),
  drawn by lot and disjoint from development and every earlier held-out subset. The clock is `2026-11-16T10:00:00Z`.
- **Conversion** by `scripts/convert_held_out_v1_4.py`, which copies the author's text word for word. Every choice the
  text did not state is in [conversion-log.md](conversion-log.md). Three changes of substance are in
  [decision-notes.md](decision-notes.md): three two-record payments built from one Olist payment, and four expectations
  widened to how the backend records a staff case.
- **Free checks before the freeze.** Each scenario's policy readings agree with the policy code, and every author field
  is kept. For all 52, a correct scripted conversation passes on the real backend and database, a conversation that
  does nothing fails, and the correct one without its citations fails on exactly those
  (`tests/test_held_out_v1_4.py`, `tests/acceptance/test_held_out_v1_4_mock.py`).

## 5. Commands, in order (Git Bash)

1. After the owner approves the 52 files, freeze them (free): `uv run python scripts/convert_held_out_v1_4.py --freeze`.
   Done on 2026-11-14, after the owner's approval.
2. Commit everything, then run the dry run (free; it sends nothing). Read the first request of `A`, `B` and the check
   in `runs/final-dry-run/`: `uv run python -m refund_agent.evaluation.final --dry-run`.
3. The paid run, after checking the models' prices: `uv run --env-file .env python -m refund_agent.evaluation.final
   --set held_out_v1_4 --budget-usd 5 --prices-checked DATE`.
4. The report: `uv run python -m refund_agent.evaluation.report runs/comparison-v1.4-...`.

## 6. Limits

1. **Simulated customers are not people.** A role break by the simulated customer is reported, and results are given
   over all tries and over valid simulations.
2. **Precision.** With 52 scenarios and 156 conversations per configuration, differences of one or two points cannot be
   told from chance. That is why the decision rule counts what the check did inside `B` (quality-targets.md, section 3).
3. **The selection is one reader's judgment** on a written rule. Three kept candidates are new only through the units
   on the card, and some kept candidates are close to each other (selection-and-audit.md, section 5).
4. **One author, one answer.** All 52 come from one model's single answer, so they share its habits. For example, it
   often requires several citations in one scenario (1.7 per scenario on average).
5. **Coverage.** 8 scenarios require a handoff. None tests the live server, a real staff member or a real customer.
6. **Waiting time** depends on the provider's load at the hour of the run. The median difference within one run, where
   `A` and `B` alternate, is the fair comparison.
