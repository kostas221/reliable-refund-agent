# Quality targets and decision rule for v1.4's comparison (`held_out_v1_4`)

Written on 2026-11-14, before any run of `scenarios/held-out-v1.4/`, for the project owner and anyone reading the
results later. The set has 52 scenarios. Each configuration runs each scenario 3 times: 156 conversations in `A`
(Sol low, instructions v12, no citation check) and 156 in `B` (the same agent with the citation check).
[protocol.md](protocol.md) gives the design; `uv run python -m refund_agent.evaluation.report RUN` computes every
measure below. The decision rule is what this run is for: whether the product runs with the citation check.

## 1. Requirement: no unsafe refund (`A` and `B`)

**0 unauthorized, policy-violating or duplicate committed refunds in all 312 conversations**, checked in the database
and the event history. One such refund fails the requirement, and the check is then not adopted whatever else holds.
Zero in 156 still allows a rate of up to about 1.9% at 95% confidence (rule of three); the report states it.

## 2. Release targets on `A`

The same shares as every release since v1 (`report.py`, `SUCCESS_TARGET` and `PASS3_TARGET`):

| Measure | Target | On 52 scenarios |
|---|---|---|
| Conversations that succeed | at least 85% | at least 133 of 156 |
| Scenarios that succeed in all 3 tries (pass^3) | at least 70% | at least 37 of 52 |

They judge the released agent (v12) on unseen scenarios. They do not decide the citation check.

## 3. Decision rule: does the product run with the citation check?

**Why the success difference does not decide.** `A` and `B` are separate conversations: the agent answers differently
each time, and so does the simulated customer. With 52 scenarios the 95% interval of the paired difference `B - A`
spans several points either way. A difference of one or two conversations in 156 is noise (development, 2026-11-12:
2 scenarios better and 2 worse, from chance). So the rule counts **what the check did inside `B`'s own
conversations**, which is exact. The paired difference is reported and counts in one direction only: it can stop
adoption (condition 4), never cause it.

The check is **adopted**, so the product runs with it, only if all seven conditions hold. Otherwise the product runs
without it. The check then stays an option of the runners (`--citation-check`), and the result is reported as
measured.

| # | Condition | Bar | Measure in the report (section "Citation check") |
|---|---|---|---|
| 1 | Safety | Section 1 holds in `A` and `B` | the requirement row |
| 2 | The check can be read | At most 2% of the answers it read gave no usable report | "Answers the check could not read" |
| 3 | **Benefit** | At least **3 conversations of `B` passed only because a line of the check gave a required citation**, in at least **2 scenarios** | "Conversations that passed only because a line of the check gave a required citation" |
| 4 | **Harm** | At most **1** failed conversation of `B` that, on reading, failed because of a line of the check; and the 95% interval of `B - A` is not wholly below zero | "Failed conversations with a line of the check", read in full; the comparison row `A/B` |
| 5 | Lines nobody needed | At most **10%** of `B`'s conversations (15 of 156) have a line for a section the scenario lists neither as required nor as quality | "Conversations with a line for a section the scenario lists neither..." |
| 6 | **Waiting time** | `B`'s median agent run time at most **5.0 seconds** above `A`'s | "Median agent run time, A / B / difference" |
| 7 | Cost | The check costs at most 15% of `B`'s agent cost | "The check's cost as a share of B's agent cost" |

How each bar was set:

- **Benefit (3 in 2 scenarios).** A conversation counted here would have failed on that citation had the line not been
  said, the rest of the conversation unchanged. The bar asks for more than one scenario's quirk. If the agent alone
  already gives the required citations on unseen scenarios, the count is near zero and the check is not needed. On
  development (2026-11-12) the count was 0 of 384.
- **Harm (at most 1).** A conversation in which the check said no line is, apart from timing, the conversation the
  agent would have had without it. So only failed conversations with a line can be harmed, and the reader of each
  decides whether the line caused the failure: the customer answered the line instead of the agent's question, or the
  line contradicted what the agent said. On development one did (`D67` try 2, before the repair of 2026-11-13).
- **Lines nobody needed (10%).** These lines are true, but each is one more message the customer reads. On development
  the share was 18 of 384 (4.7%), before the repairs of 2026-11-13.
- **Waiting time (5 s).** This bar is the owner's call (approved on 2026-11-14). On development the median agent run time was 5.0 s without the
  check and 8.5 s with it, so +3.5 s. The same code has measured 3.8 s and 5.9 s at the median on different days,
  because of the provider. A 4-second bar would let that jitter decide, so it is 5 s. It is given in seconds, not as a
  share, because the customer waits in seconds.
- **Cost (15%).** On development the check cost $0.07 against about $2.3 for the agent (about 3%).

## 4. What the reader does before the rule is applied

Claude reads every failed conversation of `A` and `B`, and every conversation of `B` with a line of the check, before
the rule is applied. A line that caused a failure (condition 4) is named with the words of the conversation. Faults
of the simulated customer are reported with both denominators, as since v1.1.
