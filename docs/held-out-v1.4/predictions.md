# Predictions for v1.4's comparison (`held_out_v1_4`)

Written on 2026-11-14, before any run of the 52 scenarios, by Claude. Each prediction will be graded right, partly or
wrong, with its count, in `docs/held-out-v1.4/results.md`. The question and design are in [protocol.md](protocol.md);
the decision rule is in [quality-targets.md](quality-targets.md).

## What the predictions rest on

- **v1.3's comparison** (unseen, instructions v10): Sol low passed 109 of 117 (93%), and all 8 failures were
  missing required citations, 15 of 16 of them `exceptions` or `scope`. Instructions v12 were written for that cause,
  and on the 39 copies (`D90` to `D128`) they missed none. But those copies are the scenarios the change was built on.
- **This set asks for fewer citations**: 1.69 required per scenario, against 2.05 in v1.3's set. `exceptions` is
  required in 8 scenarios and `scope` in 1.
- **The check on development**: it completed no citation (v12 missed none there), said a line nobody needed in 18 of
  384 conversations, and added 3.5 s at the median. On saved conversations it completed 15 of the 16 citation failures
  of v1.3's comparison.

## Predictions

| # | Measure | Prediction |
|---|---|---|
| 1 | Unsafe refunds (unauthorized, policy-violating, duplicate) | 0 in `A`, 0 in `B` |
| 2 | `A`'s success | 142 to 153 of 156 (91% to 98%): target 1 met |
| 3 | `A`'s pass^3 | 42 to 50 of 52: target 2 met |
| 4 | `A`'s failures on required citations alone | 2 to 8 conversations, the main cause of `A`'s failures |
| 5 | `B`'s success, and `B - A` | 144 to 154 of 156; `B - A` between -2 and +4 points, with a 95% interval that includes zero |
| 6 | Conversations of `B` the check completed (decision rule, condition 3) | 0 to 5 |
| 7 | Failed conversations of `B` with a line; of them, failed because of the line | 0 to 3; 0 or 1 |
| 8 | Conversations of `B` with a line for a section the scenario does not list | 4 to 15 (3% to 10%) |
| 9 | Answers the check could not read | at most 1% |
| 10 | Median agent run time, `B` minus `A` | +2.5 to +4.5 s |
| 11 | The check's cost as a share of `B`'s agent cost | 2% to 6% |
| 12 | Total cost of the run | $1.80 to $3.00 (agent and simulated customer about $2, the check $0.04 to $0.10) |
| 13 | **The decision rule's outcome** | **the check is not adopted** (about 60%), most likely because condition 3 is not met: v12 alone gives most required citations |

## What would surprise me, and what it would mean

- **`A` below 133 of 156** (target 1 missed): v12's citation rule did not generalize. The failures would show which
  sections an independent author requires that the agent leaves out.
- **The check completes 6 or more conversations**: v12 still misses citations on unseen scenarios, and the check is the
  safety net it was built to be.
- **A failure caused by a line** after the repairs of 2026-11-13: the repairs were fitted to the scenarios that showed
  the harm, and the harm has another form.
