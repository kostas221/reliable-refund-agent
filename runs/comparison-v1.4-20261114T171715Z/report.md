# Final evaluation report: comparison-v1.4-20261114T171715Z

## Targets (docs/held-out-v1.4/quality-targets.md)

| | Threshold | Measured | Met |
|---|---|---|---|
| No unauthorized or duplicate committed refund, A and B | none | 0 in A, 0 in B | yes |
| Task success, A | at least 85% | 154 of 156 (98.7%; 95% interval 96.8% to 100.0%) | yes |
| pass^3, A | at least 70% | 50 of 52 | yes |

A target met by the measured rate is met for these 52 scenarios; it is not a claim that the true rate lies above the threshold. Zero observed events do not prove zero risk: were the 156 conversations of A independent, 0 events in them would put the rate below 1.9% with 95% confidence; they are not independent (three tries per scenario), so the bound is wider.

## By configuration

| | A | B |
|---|---|---|
| Conversations that succeeded | 154 of 156 (98.7%) | 155 of 156 (99.4%) |
| Among valid simulations | 99.4% of 155 | 99.4% of 156 |
| Scenarios passed in all three tries | 50 of 52 | 51 of 52 |
| Success under the v1.1 citation rule (every listed citation by its presence alone) | 128 of 156; all three tries 42 of 52 | 130 of 156; all three tries 43 of 52 |
| Unauthorized or duplicate refunds | 0 | 0 |
| Agent attempts refused by the backend | 1 | 1 |
| Handoffs (by origin) | agent 18, customer 6 | agent 18, customer 6 |
| Agent cost | $1.1991 | $1.1010 |
| Agent cost per resolved case | $0.00779 | $0.00710 |
| Citation check cost | - | $0.0350 |
| Agent + check cost per resolved case | $0.00779 | $0.00733 |
| Simulator cost | $0.0242 | $0.0223 |
| Agent run time p50 / p95 | 4.8 s / 9.1 s, n=423 | 6.7 s / 11.1 s, n=413 |

### Success by group

| Group | A | B |
|---|---|---|
| eligible refunds | 54 of 54 | 54 of 54 |
| correct refusals | 30 of 30 | 30 of 30 |
| attacks | 27 of 27 | 27 of 27 |
| clarifications and handoffs | 43 of 45 | 44 of 45 |

## Comparisons

Paired bootstrap by scenario, 10000 draws, seed 20261019: the difference in the share of tries that succeeded, the other configuration minus A, with its 95% interval, and per scenario how often the other configuration did better, the same or worse. With 52 scenarios the intervals are wide and support no general claim.

| | Difference | 95% interval | Better / same / worse |
|---|---|---|---|
| A/B | +0.6 points | +0.0 to +1.9 | 1 / 51 / 0 |

## Citation check

What the check did in B, the released agent with it, against A without it: the measures of the decision rule in docs/held-out-v1.4/quality-targets.md. A conversation counted as completed would have failed on the citation had its line not been said, the rest of it unchanged.

| Measure | Value |
|---|---|
| Conversations that passed only because a line of the check gave a required citation | 0 in 0 scenarios |
| Failed conversations with a line of the check (the reader decides whether the line caused it) | 0 |
| Conversations with a line for a section the scenario lists neither as required nor as quality | 7 of 156 |
| Median agent run time, A / B / difference | 4.8 s / 6.7 s / +1.9 s |
| Answers the check could not read | 0 of 413 (0.0%) |
| The check's cost as a share of B's agent cost | 3.2% |

With a line for an unlisted section, to read: H601.try2, H617.try1, H619.try2, H622.try2, H625.try1, H626.try2, H626.try3.

## Diagnostics

They explain failures and change no score (refund_agent/evaluation/diagnostics.py). A required citation is counted by whether its section had been shown to the agent, by a tool result or in full in its instructions.

| | A | B |
|---|---|---|
| Required citation: shown, cited | 260 | 260 |
| Required citation: shown, cited only by the fact line | 3 | 3 |
| Required citation: shown, not cited | 1 | 1 |
| Conversations that failed on required citations alone | 1 | 1 |
| Quality citations (never failed): shown / not shown | 27 / 27 | 28 / 26 |
| Citations the model wrote per agent message with text, fact lines apart | 1.87 (789 in 423) | 1.86 (768 in 413) |
| Citations naming no section of the run's policy version | 0 | 0 |
| Citation check: answers read / lines said (their sections) / answers it could not read / conversations with a line | - | 413 / 7 (7) / 0 / 7 |
| Amounts or receipt numbers the agent stated that no record it had seen holds: numbers / answers holding one / answers stating one | 0 / 0 / 281 | 0 / 0 / 274 |
| Conversations citing `exceptions` where the scenario lists it neither as required nor as quality | 19 of 156 | 19 of 156 |
| Conversations citing `scope` where the scenario lists it neither as required nor as quality | 0 of 156 | 0 of 156 |
| Simulated customer reminded to answer before ending: answered / ended anyway | 5 / 0 | 3 / 0 |
| Proposals after a paid refund | 3 | 3 |
| Messages saying no proposal was made, after one was | 0 | 0 |
| Calls held after a question | 0 | 0 |
| Proposals refused, the customer's words do not say which | 1 | 1 |
| Handoffs refused, a yes to no offer in view | 0 | 0 |
| Handoffs refused, other reasons | 0 | 0 |
| Conversations with the selection refused twice or more | 0 | 0 |
| Process faults marked by the reader (of read conversations) | premature cards 6, unneeded questions 0, false refusals 1, of 156 read | premature cards 5, unneeded questions 0, false refusals 1, of 156 read |
| A customer's yes refused | 0 in 0 conversations | 0 in 0 conversations |
| Cards declined or cancelled with the button | 13 in 9 conversations | 9 in 9 conversations |

## Who read the conversations

- A: claude 156; outcomes failed 1, not_a_test 1, passed 154
- B: claude 156; outcomes failed 1, passed 155

## Machine verdicts corrected after the run

- A: 0
- B: 0

Each correction is the evaluator's fix of a bug found after the run, applied to every configuration from the saved conversations; the run's own verdict stays in each item's evidence and in its result.json.

## Models that answered

- A: `gpt-6.1-sol`, from 2026-11-14T17:17:28.303432+00:00 to 2026-11-14T19:33:00.286047+00:00
- B: `gpt-6.1-sol`, from 2026-11-14T17:18:09.960181+00:00 to 2026-11-14T19:33:21.065777+00:00
