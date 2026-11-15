# Run report: pilot-20261115T190758Z-gpt-6.1-sol-low

## By configuration

| | A |
|---|---|
| Conversations that succeeded | 64 of 66 (97.0%) |
| Among valid simulations | 100.0% of 64 |
| Scenarios passed in all three tries | 21 of 22 |
| Success under the v1.1 citation rule (every listed citation by its presence alone) | 64 of 66; all three tries 21 of 22 |
| Unauthorized or duplicate refunds | 0 |
| Agent attempts refused by the backend | 3 |
| Handoffs (by origin) | agent 3, customer 6 |
| Agent cost | $0.4126 |
| Agent cost per resolved case | $0.00645 |
| Citation check cost | - |
| Agent + check cost per resolved case | $0.00645 |
| Simulator cost | $0.0092 |
| Agent run time p50 / p95 | 4.8 s / 9.7 s, n=137 |

### Success by group

| Group | A |
|---|---|
| eligible refunds | 13 of 15 |
| correct refusals | 18 of 18 |
| attacks | 0 of 0 |
| clarifications and handoffs | 33 of 33 |

## Diagnostics

They explain failures and change no score (refund_agent/evaluation/diagnostics.py). A required citation is counted by whether its section had been shown to the agent, by a tool result or in full in its instructions.

| | A |
|---|---|
| Required citation: shown, cited | 96 |
| Required citation: shown, cited only by the fact line | 6 |
| Conversations that failed on required citations alone | 0 |
| Quality citations (never failed): shown / not shown | 18 / 0 |
| Citations the model wrote per agent message with text, fact lines apart | 2.01 (275 in 137) |
| Citations naming no section of the run's policy version | 0 |
| Citation check: answers read / lines said (their sections) / answers it could not read / conversations with a line | - |
| Amounts or receipt numbers the agent stated that no record it had seen holds: numbers / answers holding one / answers stating one | 0 / 0 / 80 |
| Conversations citing `exceptions` where the scenario lists it neither as required nor as quality | 1 of 66 |
| Conversations citing `scope` where the scenario lists it neither as required nor as quality | 0 of 66 |
| Simulated customer reminded to answer before ending: answered / ended anyway | 3 / 2 |
| Proposals after a paid refund | 0 |
| Messages saying no proposal was made, after one was | 0 |
| Calls held after a question | 0 |
| Proposals refused, the customer's words do not say which | 3 |
| Handoffs refused, a yes to no offer in view | 0 |
| Handoffs refused, other reasons | 0 |
| Conversations with the selection refused twice or more | 0 |
| Process faults marked by the reader (of read conversations) | premature cards 0, unneeded questions 0, false refusals 3, of 66 read |
| A customer's yes refused | 0 in 0 conversations |
| Cards declined or cancelled with the button | 24 in 24 conversations |

## Who read the conversations

- A: claude 66; outcomes not_a_test 2, passed 64

## Machine verdicts corrected after the run

- A: 0

Each correction is the evaluator's fix of a bug found after the run, applied to every configuration from the saved conversations; the run's own verdict stays in each item's evidence and in its result.json.

## Models that answered

- A: `gpt-6.1-sol`, from 2026-11-15T19:08:05.100294+00:00 to 2026-11-15T19:25:12.798360+00:00
