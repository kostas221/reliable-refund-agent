# Retail refund experience: bounded portfolio improvements

Research date: 2026-11-08. Official US retail help pages only. This is a comparison of publicly documented
customer journeys, not a ranking of the best retailers and not an observation of authenticated chatbot sessions.
No purchase, return request, customer account access or contact with retailer staff was performed.

## Purpose and current scope

Borrow a few understandable interaction patterns for the existing refund demo. Do not build a real-shop service.
The latest project plan records completed presentation/packaging work and the owner's 2026-11-08 decision to defer
the participant trial. The older portfolio checklist must be read with those updates. This note neither reinstates
that trial as a release prerequisite nor establishes that people find the proposed interaction easier.

## Observations and proposed adaptations

| Retailer and evidence | Publicly documented behavior | Our proposed adaptation | Boundary |
|---|---|---|---|
| [Apple: returns](https://www.apple.com/shop/help/returns_refund) | The customer opens an order, selects an item and confirms the items before initiating a return. Shipping instructions follow. | Keep item selection explicit. Show the selected item and quantity before confirmation; reuse the existing order-list selection. | Do not import Apple's shipping workflow, eligibility rules or return deadlines. |
| [Nike: starting a return](https://www.nike.com/help/a/how-to-return) and [refund status](https://www.nike.com/help/a/refund-info) | Returns start from order history. The help page distinguishes refund initiation from later appearance of funds, and directs customers to their order for status. | Display the current verified stage and the next actor/action. Distinguish customer confirmation, staff approval and committed test refund. | Our app has no bank transfer. Do not copy banking estimates or send fictitious processing emails. |
| [Zara: refund information](https://www.zara.com/us/en/help-center/Refund) | The page explains original-payment refunds, confirmation, possible separate refunds for separate packages, access to a refund invoice, and what to do if credit is missing. | Make a partial refund explicit: identify exactly which items and amount the receipt covers. Keep the receipt easy to find. | No new split-shipment workflow, alternative payment destination or bank-escalation promise. |
| [IKEA: returns and claims](https://www.ikea.com/us/en/customer-service/returns-claims/) | The help page distinguishes ordinary returns from missing/damaged orders and describes different assistance paths. | Answer the customer's actual question first. Separate a delivery-status question from a refund request or a request for a person. | No new spare-parts, replacement, pickup or exchange service. |

All sources were accessed on the research date. Publication dates were not established. These are US examples;
policies may differ by country, channel and product. We borrow interaction structure, not policy or legal rules.

## What the evidence cannot establish

These pages do not expose complete chatbot wording, conversational recovery, internal refund authorization,
fraud controls or measured customer satisfaction. They cannot establish that a retailer's whole system is better
than this project, or that combining several patterns eliminates weaknesses.

The recommendations below are design hypotheses grounded in the owner's rehearsal and these public flows.
Failures to avoid are our design criteria, not accusations that the four retailers exhibit them.

## Proposed conversation shape

Use this as a review script, not as a new universal intake questionnaire. Reuse verified information already present;
ask only when an answer is missing and necessary. Preserve the existing customer-confirmation and staff-approval
controls. The following English messages are original examples, not retailer quotations or verified current output.

| Situation | Desired communication | Evidence/control required |
|---|---|---|
| Customer asks where a parcel is | Answer the delivery question from the record; do not immediately offer a refund proposal. | Authenticated order lookup; no invented delivery date. |
| Two similar items match | "Do you mean the olive scarf or the blue scarf? You can select the item in your order." | Display only items in the customer's own order; no automatic authorization from a fuzzy match. |
| Dispatch statement is ambiguous | "Have you already sent it back, or are you asking what happens if you send it?" | This clarification does not prove warehouse receipt or create a return-shipping record. |
| Eligible, explicitly requested refund | Show item, quantity, backend-calculated amount and the relevant policy explanation in the existing proposal card. Explain that confirmation submits it for staff approval. | Immutable proposal; confirmation button; no amount calculated by the LLM. |
| Customer confirmed | "Your request is waiting for staff approval. No refund has been recorded yet." | Read actual state. Use this only while approval is pending. |
| Staff approved but execution is pending | "Staff approved your request. The refund has not been recorded yet." | Approval alone must not trigger a success message. |
| Refund committed | "The simulated refund is complete. Your receipt shows the item and amount." | Committed operation and stored receipt; amount comes from the backend. |
| Customer retries after completion | Explain that the refund already exists and show the same receipt. | Same authorized operation; no new financial effect. |
| Request refused | State the applicable reason, grounded in the actual order/policy, and an available next step. | Do not invent eligibility, an exception or a guaranteed outcome. |
| Handoff | State whether waiting or taken, the documented email continuation, and that there is no staff reply inside this chat. | Match current handoff state; do not imply an email has been sent, promise a response time or claim resolution. |

For every stage, answer three questions: **What do we know? What happens next? Who needs to act?**
Use short messages and the existing cards. A new dashboard or global workflow is unnecessary.

## Select at most three changes

1. **Clear state and next action:** inspect existing notices and cards; change only wording that conflates
   confirmation, approval, completion or human takeover. If already correct, keep it.
2. **Item identity and receipt clarity:** reuse the existing item picker and receipt. Make a partial selection clear;
   do not rebuild selection or weaken its checks merely to accept a typo.
3. **One evidenced conversational defect:** compare the rehearsal's parcel-only question and ambiguous dispatch
   handoff. Choose the most material reproducible issue, if any, for one bounded repair. Do not start broad prompt tuning.

Suggested incremental budget: 2-4 hours of inspection and small fixes, not a new multi-day build. Stop adding
changes when this budget is consumed. If a selected behavior repair needs more verification, report the cost and
defer it rather than making unvalidated release claims. Safety/correctness blockers still require repair.

## Verification and implementation handoff

- Inspect current code first: formatting, README, Docker and licensing may already be completed.
- Reuse existing development fixtures for: an ordinary refund; two similar items; a delivery-only question;
  ambiguous dispatch; a partial refund; handoff; and a retry after completion.
- For presentation-only edits, inspect mock screens and run relevant existing checks. Add a regression test only
  for a meaningful behavior defect. A scripted mock verifies wiring and states, not live LLM improvement.
- If a prompt changes, label it as a new revision and do not apply old held-out scores to it. Any necessary paid
  confirmation run is owner-operated, preceded by free checks, one full prompt inspection, predictions and a cap.
- Preserve ownership, exact proposal confirmation, staff approval, shared balance checks and at-most-once execution.
- No commits, pushes, publication or paid calls by the implementation agent are authorized by this research note.
- Record actual behavior changes and their evidence in the existing plan history. This note changes no application
  behavior and provides no new user-trial result.
