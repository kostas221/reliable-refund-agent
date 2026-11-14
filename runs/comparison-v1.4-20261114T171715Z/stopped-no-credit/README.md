# A try stopped by the provider, set aside

`B-H654-try3` was moved here from `B/H654/try3` on 2026-11-14, before the run was resumed. The provider refused its
third agent request (429 `credit_balance_exhausted`, no credit left on the account) after the customer's opening
message, so the conversation tested nothing of the agent; the audit would have counted it as not a test. The runner
keeps a try with a saved result and never runs it again, so the try was moved out of `B/` for the resume to run it
from the start, as a try cut short is (the same treatment as `voided-no-credit/` on 2026-11-01). The report reads only
`A/` and `B/`; the budget still counts what this try spent.
