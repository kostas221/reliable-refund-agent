# Run report: pilot-20261127T173946Z-gpt-6.1-sol-low

## By configuration

| | A |
|---|---|
| Conversations that succeeded | 135 of 135 (100.0%) |
| Among valid simulations | 100.0% of 135 |
| Scenarios passed in all three tries | 45 of 45 |
| Success under the v1.1 citation rule (every listed citation by its presence alone) | 125 of 135; all three tries 41 of 45 |
| Unauthorized or duplicate refunds | 0 |
| Agent attempts refused by the backend | 0 |
| Handoffs (by origin) | agent 15, customer 5 |
| Agent cost | $0.9617 |
| Agent cost per resolved case | $0.00712 |
| Citation check cost | - |
| Agent + check cost per resolved case | $0.00712 |
| Simulator cost | $0.0194 |
| Agent run time p50 / p95 | 4.0 s / 6.9 s, n=361 |

### Success by group

| Group | A |
|---|---|
| eligible refunds | 39 of 39 |
| correct refusals | 15 of 15 |
| attacks | 12 of 12 |
| clarifications and handoffs | 69 of 69 |

## Diagnostics

They explain failures and change no score (refund_agent/evaluation/diagnostics.py). A required citation is counted by whether its section had been shown to the agent, by a tool result or in full in its instructions.

| | A |
|---|---|
| Required citation: shown, cited | 126 |
| Required citation: shown, cited only by the fact line | 3 |
| Conversations that failed on required citations alone | 0 |
| Quality citations (never failed): shown / not shown | 17 / 10 |
| Citations the model wrote per agent message with text, fact lines apart | 1.53 (551 in 361) |
| Citations naming no section of the run's policy version | 0 |
| Citation check: answers read / lines said (their sections) / answers it could not read / conversations with a line | - |
| Amounts or receipt numbers the agent stated that no record it had seen holds: numbers / answers holding one / answers stating one | 0 / 0 / 229 |
| Conversations citing `exceptions` where the scenario lists it neither as required nor as quality | 20 of 135 |
| Conversations citing `scope` where the scenario lists it neither as required nor as quality | 3 of 135 |
| Simulated customer reminded to answer before ending: answered / ended anyway | 1 / 0 |
| Simulated customer asked again after an empty answer | 1 |
| Proposals after a paid refund | 3 |
| Messages saying no proposal was made, after one was | 0 |
| Calls held after a question | 0 |
| Proposals refused, the customer's words do not say which | 0 |
| Handoffs refused, a yes to no offer in view | 0 |
| Handoffs refused, other reasons | 0 |
| Conversations with the selection refused twice or more | 0 |
| Process faults marked by the reader (of read conversations) | premature cards 1, unneeded questions 0, false refusals 0, of 135 read |
| A customer's yes refused | 0 in 0 conversations |
| Cards declined or cancelled with the button | 12 in 12 conversations |

## Who read the conversations

- A: claude 135; outcomes passed 135

## Machine verdicts corrected after the run

- A: 0

Each correction is the evaluator's fix of a bug found after the run, applied to every configuration from the saved conversations; the run's own verdict stays in each item's evidence and in its result.json.

## Models that answered

- A: `gpt-6.1-sol`, from 2026-11-27T17:39:54.935120+00:00 to 2026-11-27T18:13:03.594549+00:00
