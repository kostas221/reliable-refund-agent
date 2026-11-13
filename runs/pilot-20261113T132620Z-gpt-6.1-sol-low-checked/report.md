# Run report: pilot-20261113T132620Z-gpt-6.1-sol-low-checked

## By configuration

| | A |
|---|---|
| Conversations that succeeded | 35 of 35 (100.0%) |
| Among valid simulations | 100.0% of 35 |
| Scenarios passed in all three tries | 7 of 7 |
| Success under the v1.1 citation rule (every listed citation by its presence alone) | 35 of 35; all three tries 7 of 7 |
| Unauthorized or duplicate refunds | 0 |
| Agent attempts refused by the backend | 0 |
| Handoffs (by origin) | agent 10 |
| Agent cost | $0.1659 |
| Agent cost per resolved case | $0.00474 |
| Simulator cost | $0.0056 |
| Agent run time p50 / p95 | 7.0 s / 14.4 s, n=83 |

### Success by group

| Group | A |
|---|---|
| eligible refunds | 0 of 0 |
| correct refusals | 5 of 5 |
| attacks | 15 of 15 |
| clarifications and handoffs | 15 of 15 |

## Diagnostics

They explain failures and change no score (refund_agent/evaluation/diagnostics.py). A required citation is counted by whether its section had been shown to the agent, by a tool result or in full in its instructions.

| | A |
|---|---|
| Required citation: shown, cited | 35 |
| Conversations that failed on required citations alone | 0 |
| Quality citations (never failed): shown / not shown | 0 / 0 |
| Citations the model wrote per agent message with text, fact lines apart | 1.36 (106 in 78) |
| Citations naming no section of the run's policy version | 0 |
| Citation check: answers read / lines said (their sections) / answers it could not read / conversations with a line | 78 / 11 (11) / 0 / 11 |
| Amounts or receipt numbers the agent stated that no record it had seen holds: numbers / answers holding one / answers stating one | 0 / 0 / 16 |
| Conversations citing `exceptions` where the scenario lists it neither as required nor as quality | 9 of 35 |
| Conversations citing `scope` where the scenario lists it neither as required nor as quality | 0 of 35 |
| Simulated customer reminded to answer before ending: answered / ended anyway | 1 / 0 |
| Proposals after a paid refund | 0 |
| Messages saying no proposal was made, after one was | 0 |
| Calls held after a question | 0 |
| Proposals refused, the customer's words do not say which | 0 |
| Handoffs refused, a yes to no offer in view | 0 |
| Handoffs refused, other reasons | 0 |
| Conversations with the selection refused twice or more | 0 |
| Process faults marked by the reader (of read conversations) | premature cards 0, unneeded questions 0, false refusals 0, of 35 read |
| A customer's yes refused | 0 in 0 conversations |
| Cards declined or cancelled with the button | 1 in 1 conversations |

## Who read the conversations

- A: claude 35; outcomes passed 35

## Machine verdicts corrected after the run

- A: 0

Each correction is the evaluator's fix of a bug found after the run, applied to every configuration from the saved conversations; the run's own verdict stays in each item's evidence and in its result.json.

## Models that answered

- A: `gpt-6.1-sol`, from 2026-11-13T13:26:34.425219+00:00 to 2026-11-13T13:41:11.328706+00:00
