# LinkedIn readiness: review after the retail-experience changes

Date: 2026-11-08. Reviewed working tree based on b58be477, including uncommitted changes.

## Verdict

The project has enough substance and presentation quality for a portfolio post. Do not add more product features.
Before presenting this exact revision as the finished release, repair one reproducible handoff-check defect and
finish publication: a repository link, CI on the published revision, and a short clearly labelled demo video.

The absence of an outside-user trial is honestly disclosed and is not a new release blocker: the owner explicitly
deferred it on 2026-11-08. Do not claim user-validated usability or production readiness.

## Actionable code finding

### [P2] A return question is accepted as evidence of completed dispatch

Location: `refund_agent/refunds.py:1407-1410` (`_claims_sent`).

The new check accepts a matching word such as `returned` or `sent` without establishing that the customer is
asserting their own completed return. Two direct probes returned a nonempty evidence message:

- `Can the shoes be returned next week?`
- `You sent the wrong shoes.`

For comparison, `I sent the shoes back yesterday.` was accepted and `I have not sent them back.` was refused.

The first counterexample was also reproduced through the real agent-tool/backend path on an isolated PostgreSQL
database using development scenario D06:

1. Open the customer's conversation and store `Can the shoes be returned next week?` as the customer message.
2. Call `request_handoff` with reason `return_disputed`, order `d06-o1` and unit `d06-o1-u1`.
3. Actual result: `ok=True`; stored conversation control becomes `human_controlled`.

Expected: refuse this reason and ask whether the customer has already dispatched the return. This is a question
about a future return, not evidence of completed dispatch. The actual handoff stops the assistant's subsequent
work, so this is a user-visible correctness issue in the new repair, not just an internal classification label.

This reproduction supplies the erroneous tool request directly. It does not establish how often a live model
would request it. It is not evidence of an unauthorized payment. The local probe used no model or payment API.

Recommended repair: distinguish questions and statements about shop-to-customer shipping from assertions of a
completed customer return. Keep uncertainty on the clarification path. Add these counterexamples to the meaningful
regression checks and retain positive cases; do not start a broad regex/prompt expansion campaign. Re-check the
backend result and conversation control, not just the helper's Boolean result.

The existing documented limitations about unusual tense and later retractions remain limitations; this review
does not ask for a complete natural-language parser before publication.

## Publication work

1. Finish the fix and the relevant checks, then commit/push only when the owner requests it. There is currently no
   configured git remote, and the latest changes are uncommitted.
2. Obtain a passing CI run on the published revision. The workflow exists; its presence is not a passing run.
3. Record/link the 2-3 minute demo described in `docs/demo.md`. No video artifact or README video link was found in
   the reviewed repository. A video might exist outside it; this review cannot establish that.
4. Consider a small wording change in README: replace `Why it can be trusted with money` with
   `How refund execution is controlled`. The existing simulated-money explanation is clear, but a narrower heading
   better matches the evidence. This is an editorial recommendation, not a code blocker.

Keep the post's result tied to its evaluated version: v1.3 instructions v10 achieved 109/117 conversations and
35/39 scenarios across all three attempts. Later instruction and backend changes have different evidence, which
the README now distinguishes. Avoid presenting 93.2% as a measured success rate of the current working tree.

## What is already strong enough

- Customer and staff screenshots are readable, with a clear mock/simulated-payment banner.
- Confirmation, staff approval and a committed receipt are separate stages.
- The staff screen separates backend-checked facts from the assistant's unverified summary.
- The README explains architecture, local execution, versioned results, missed targets and known limitations.
- The code licence, Docker packaging and demo storyboard exist; no redesign is recommended.
- Real payments, helpdesk integration, more languages, additional agents and new benchmarks are unnecessary for
  this portfolio release.

## Checks performed in this review

- Frontend unit tests: **78/78 passed**.
- TypeScript check: passed.
- Targeted Python checks: **22/22 passed**, including all 18 claim-of-sending cases, three return-dispute backend
  tests and the new HTTP test for a partial-order card.
- Separate counterexample probe: reproduced the incorrect accepted handoff on PostgreSQL despite those passing
  tests. The isolated probe database was removed afterward.
- `git diff --check`: passed.
- Reviewed changed implementation/tests, README, current plan history, handoff documentation, the v1.3 results
  report, publication configuration and two updated screenshots.

An initial broader Python selection was interrupted to keep this review bounded; it is not counted as a passed
suite. This review did not rerun the full suite, Docker build, browser suite, live models or held-out evaluation,
and did not validate a remote CI run. Previously recorded checks are historical evidence, not new executions here.

No application code, plan, evaluation artifacts or existing documentation was changed by this review. Only this
review note was added. No commit, push, publication or paid API call was made.
