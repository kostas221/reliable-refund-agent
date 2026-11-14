# From portfolio prototype to a small-shop refund service

Research date: **2026-11-07 (Europe/Athens)**.

Audience: the owner and the implementation model that will check this report against the repository before adopting anything.

## Status, evidence and scope

This is outside research, not an implementation plan amendment, a production readiness certificate, or a new code audit. The seven gaps in the supplied research request are treated as the owner's description of the current system. The earlier review's state must not be assumed current. Existing uncommitted work, the ongoing user trial and the frozen plan must be preserved. No application files, policies, scenarios or run results were changed for this research; no paid model calls, payment requests or benchmark runs were made.

**Recommendation:** finish the portfolio release separately. For a subsequent real-shop pilot, retain staff approval for every refund, add a complete human communication path, represent returns as a lifecycle, and integrate exactly one commerce source and one payment provider. Do not buy an enterprise agent platform or rebuild the application around one.

**Important architecture qualification:** a PostgreSQL transaction cannot atomically commit an external payment-provider request. Preserve atomic local authorization, balance reservation and durable execution intent; obtain external-effect safety through provider idempotency, status retrieval and reconciliation. Do not carry the test-ledger's single-transaction description unchanged into a real-money claim. The transactional outbox pattern addresses dual writes; payment providers document their own retry semantics separately. [AWS pattern][S01] [Stripe idempotency][S02]

Evidence labels used throughout:

- **P:** primary documentation, source code, release history, law or original research. A vendor's API reference is P for its documented contract, not proof of its private implementation.
- **M:** vendor marketing/product narrative. Evidence of what the vendor claims, not independent proof of effectiveness.
- **Recommendation / estimate:** this report's proposed design, acceptance test or effort estimate, not an observed outcome.
- **Not documented:** not established in the public sources examined; it does not mean the company lacks the mechanism.

All linked live documentation, prices, repositories and release pages were accessed **2026-11-07**. Where no stable publication date is exposed, that is the source date used here, explicitly an access date. Exact publication dates are included where verified in the source register. Prices are snapshots, not quotations; taxes, regional eligibility, contracts, infrastructure and model charges may differ.

## 1. One-page recommendation: ten changes ranked by value for effort

One effort day means **six focused engineering hours**, approximately two or three part-time sessions. These are estimates for implementation plus focused tests, not guarantees. The first three are small improvements; the payment and identity work are mandatory before real money even though they rank lower by effort efficiency. Dependencies determine execution order. Estimated total for this limited pilot track: **20–35 days / 120–210 hours**, excluding legal advice, account approval, carrier contracting and continued operations. This is not work required before a LinkedIn post.

| Rank | Change and gap | Effort | Incremental cost | Risk / acceptance evidence |
|---|---|---:|---|---|
| 1 | Render readable Markdown, policy titles and local timestamps; retain machine IDs internally. Gap 5 | 0.5–1 day | $0 licence/model cost | Low; malicious links/HTML stay inert, citations map to the correct policy version, timezone-boundary tests pass |
| 2 | Select ambiguous products through authenticated order-item choices; fuzzy matching suggests candidates only. Gap 4 | 1–2 days | $0, optional MIT RapidFuzz | Medium; a typo finds the right candidate without any silent selection among near-duplicates |
| 3 | Separate intent to return from already-dispatched and received facts; ask one explicit clarification when needed. Gap 4 | 0.5–1 day | $0 deterministic tests; any later model run separately capped | Medium; “I will send”, “I sent” and ambiguous wording cannot mark a physical return as received |
| 4 | Use self-hosted Chatwoot CE for human replies, ownership and a shared queue; keep refund approval in the existing console. Gap 1 | 3–5 days | $0 CE licence locally; hosting/email operations extra | Medium; handoff plus new customer message reaches the assigned human, without restarting the model or granting payment permission |
| 5 | Add a return request with separate request, dispatch and receipt timestamps, governed by a legally reviewed policy for one market. Gap 2 | 3–5 days | $0 local code; legal review and labels not priced | High policy impact; a timely withdrawal followed by later dispatch/receipt is handled correctly under the selected jurisdiction |
| 6 | Minimize data sent to models and traces; disclose AI use and define retention/access rules. Gap 6 | 1–2 days | $0 technical baseline; legal work extra | High privacy impact; injected synthetic identifiers are absent from model requests and ordinary traces where unnecessary |
| 7 | Connect one real order source and verified customer identity; record source version and freshness. Gap 6 | 3–5 days | Local fixtures free; actual shop/API plan depends on chosen platform | High; other-customer IDs and stale order versions cannot yield a valid refund |
| 8 | Add durable payment commands, reservations, provider status handling and reconciliation; prototype with Stripe sandbox unless the pilot shop already uses a different provider. Gap 6 | 6–10 days | No funds moved in Stripe sandbox; live fees excluded | High; lost response, duplicate event, worker crash and concurrent partial refund never produce a second effect |
| 9 | Prioritize the staff queue using explicit facts and reasons, keeping every approval human. Gap 3 | 1–2 days | $0; no fraud-model purchase | Medium; flags change routing, never invent fraud, change an amount or automatically deny a legal right |
| 10 | Measure confirmed resolution, repeat contact, handoff delay, staff time and unknown payment outcomes. Gap 7 | 1–2 days | $0 local aggregation; optional tracing service later | Low/medium; known event fixtures reproduce each numerator and denominator |

Suggested scope decisions: Chatwoot replaces email-only continuation and avoids building a full helpdesk. A minimal return lifecycle replaces the single received/not-received assumption; labels, exchanges and credit remain out. One provider replaces the simulated effect only in an optional pilot mode, while mock mode stays runnable. Local metrics replace a custom analytics dashboard. Presentation changes belong to the current product; other changes are a **post-v1 track** unless explicitly traded against existing scope and logged under the frozen plan's rules.

## 2. Findings by gap

### Gap 1 — Human handoff must continue the service, not end the application

**What companies publicly document**

| Company | Public mechanism | What this does not establish |
|---|---|---|
| Intercom Fin | Human-in-the-loop can ask a teammate for information/approval, then let Fin finish in the same conversation; the examined feature is beta for email/chat with the Intercom helpdesk. [P][S06] | Approval of a reply/decision is not documented proof of immutable, single-use financial authorization |
| Zendesk | Its AI Agents Chat API correlates events with a conversation ID and handles configured escalation events. [P][S07] | Private refund locking, deduplication and staff-approval binding: **not documented** in this source |
| Ada | Playbooks have explicit steps for asking, variables and API/handoff execution. Separate handoff management supports channel-specific continuation. [P][S08] [P][S09] | A procedural editor alone does not establish transactional refund correctness |
| Gorgias | Its Order Management flow verifies customers using a code, creates requests requiring agent intervention, and warns against duplicate automatic emails in separate threads. [P, 2026-01-23][S10] | This is the documented Order Management feature, not a claim that every Gorgias automation requires manual approval |

**Adopt:** Chatwoot **Community Edition, self-hosted**, as the communication system. It supplies shared inbox/live chat and documented message APIs; the CE is MIT, while enterprise features have separate terms. The free hosted Cloud plan is not a substitute: the vendor has restricted Cloud API/webhook access to paid plans while retaining them for self-hosting. CE also does not include enterprise SLA policies or custom roles. [P][S11] [P][S12] [P][S13] [P][S14]

Proposed minimal bridge:

1. Keep a unique backend mapping between shop, conversation, authenticated customer and helpdesk conversation. Never accept the customer's claimed email or a model-supplied ID as identity.
2. Commit `human_controlled` and a durable handoff event together. Record reason, assigned owner/team, last customer message, open proposal and policy version. An AI summary is explicitly unverified.
3. Deliver the handoff to Chatwoot with a stable local event ID. Persist delivery state. On uncertain delivery, look up the existing conversation/message or require operator resolution; do not repeatedly create new cases.
4. Relay subsequent customer and staff messages with sender identity and message-ID deduplication. Authenticate callbacks, or verify events against the helpdesk API before trusting them. The bridge's service credential is not a staff financial-approval credential.
5. Show waiting status and an owner-configured response target based on actual staffed hours. Do not invent a universal “24-hour” promise. Track overdue cases locally if CE lacks the needed SLA feature.
6. Keep the existing authenticated approval console as the only financial approval route. A staff message saying “approved” remains text. Closing or reopening a helpdesk ticket must not silently re-enable the AI or execute a refund.

**Proposed acceptance tests:** takeover racing with an in-flight tool call; new message after takeover; two staff members taking the same case; duplicate/out-of-order message events; private note accidentally exposed to customer; helpdesk outage and recovery; staff reply after browser reload. Each test checks the persisted actor, ownership, message history and absence of unauthorized effects. Record handoff-to-first-human-response time for every eligible case.

**Do not:** implement a second general helpdesk, treat Graph state as an authorization record, or rely on a bot pause alone. LangGraph interrupts save state and resume execution, but nodes can re-run; the documentation explicitly requires idempotency for repeated side effects. Keep domain checks on every attempt. [P][S15]

**Effort:** 3–5 days for one local chat channel, not email/WhatsApp/voice all at once. Hosting, patching, backups and notification delivery are ongoing work.

### Gap 2 — Model returns separately from refund payments

**What companies publicly document**

| System | Mechanism | Adoption decision |
|---|---|---|
| Shopify Admin API | `returnRequest` creates a requested return requiring merchant review; `returnProcess` confirms returned quantities/disposition and can issue financial transfers. The examined latest API is 2026-10. [P][S16] [P][S17] | Borrow separate request, physical processing and financial outcome; pin an API version |
| Medusa | Separate return-requested and return-received events; refund workflows can forward an explicit idempotency key to the payment provider. [P][S18] [P][S19] | Borrow lifecycle and provider-adapter boundaries; do not migrate the application into a commerce framework |
| Saleor | Distinguishes granted refunds and transaction refund requests, with synchronous/asynchronous payment-app events and a provider reference. [P][S20] | Useful reference for approved amount versus payment execution |
| Loop Returns | Configurable triggers include manual, immediate, pre-transit, in-transit and delivered. Documentation recommends manual processing for full refunds so they can be reviewed. [P][S21] | Start manual; first scan is a deliberate business-risk choice, not a required AI feature |
| Amazon | An official staff explanation describes Refund at First Scan for eligible seller-fulfilled returns using Amazon prepaid return labels; it is not universal across return methods. [P, official staff answer; access date][S22] | Borrow event-triggered processing, not Amazon's risk tolerance or marketplace protections |
| Happy Returns | Public material describes item verification at drop-off and a chain of custody. [M][S23] | Physical verification is different from a carrier merely scanning a package; the exact detection guarantees are **not documented** |
| Narvar | Public overview describes configurable rules by profile/order/product/reason and optional first-scan refunds. [M][S24] | Borrow explicit rules and status communication; fraud-score thresholds and internal guarantees are **not documented** |
| AfterShip Returns | Documents in-transit/delivered/received triggers, resolution methods and optional item grading. The examined auto-refund feature requires Premium/Enterprise. [P][S25] | Useful state/event reference; do not enable a second autonomous refund engine alongside this backend |

**Legal correction to the supplied premise:** “the EU counts sending” is incomplete. Directive 2011/83/EU generally provides 14 days to notify withdrawal, then 14 days after notification to send goods back. For relevant sales, reimbursement may be withheld until receipt **or evidence of dispatch, whichever comes first**, with qualifications and exceptions. Brazil's Consumer Defence Code Article 49 provides a seven-day withdrawal period for covered off-premises purchases and immediate reimbursement language. These are distinct regimes; a Brazilian provider's operational refund window does not define the customer's legal rights. [P law, 2011-10-25][S26] [P law, 1990-09-11][S27]

**Adopt:** choose the pilot shop and jurisdiction before changing policy. Have that policy checked by a qualified local professional. This report identifies implementation issues, not a legal determination for a particular shop.

Proposed minimal data model:

```text
return_request
  shop_id, customer_id, order_id, item_ids/quantities
  requested_at, original_notice_message_id, policy_version, jurisdiction
  reason, decision, decided_by, decided_at

return_shipment
  return_request_id, provider_reference
  label_created_at, dispatched_at, delivered_at, inspected_at
  event_source, source_event_id, received_quantity, accepted_quantity

refund_proposal / confirmation / approval / operation
  remain separate and reference the relevant return request and immutable evidence
```

This is a proposed schema, not a claim about current repository fields. A customer's explicit withdrawal notice should retain its original timestamp even if AI processing or staff review happens later. A confirmation button for a monetary proposal must not become the only legally accepted way to record a withdrawal notice. A statement “I sent it” may record a customer assertion; it cannot mark carrier dispatch or warehouse receipt as verified.

Start with manual return instructions and human-verified receipt/evidence. First-scan refunds, return labels, exchanges and store credit add carrier, inventory, accounting and abuse-handling complexity. Defer them. A label-creation event is not proof of dispatch; a package scan is not proof of correct contents.

**Proposed acceptance tests:** request just before deadline and receipt after it; separate dispatch deadline; missing/malformed timestamps; partial return; duplicate carrier event; late delivery of an earlier event; cancelled label; empty/wrong-item return; refund already executed elsewhere. Test both policy eligibility and the approved amount. Market-specific legal cases require reviewed expected outcomes.

**Effort:** 3–5 days for the minimal local lifecycle, excluding legal review and carrier integration. It replaces the single physical-return flag; it does not add exchanges to v1.

### Gap 3 — Reduce staff work without delegating financial authority to an LLM

**What companies publicly document**

| Company | Documented or claimed mechanism | Boundary of evidence |
|---|---|---|
| Salesforce Agentforce | The documented legacy-builder verification flow uses verification codes plus variables/filters restricting subagents/actions. [P][S28] | Identity verification is not approval of the exact refund; do not assume identical mechanics across builders |
| Sierra | Agent SDK product material describes configurable goals/guardrails, composed skills including confirmation, and simulations. [M][S29] | Database locks, approval binding, idempotency lifetime and handling of ambiguous refunds: **not documented** in this public material |
| Decagon | AOPs are described as natural-language procedures translated into structured workflows, with engineering control over integrations. [M][S30] | Public narrative is not proof of atomic execution or immunity to injected instructions |
| Fin / Loop | Human input and manual review are explicit workflow options. [P][S06] [P][S21] | These show usable human gates, not a reason to remove this project's staff gate |

The existing project cannot honestly claim to be safer than these companies merely because their internal controls are unpublished. It can claim that its own controls and failure tests are inspectable.

**Adopt:** improve the approval card and queue first. Show verified order state, original payment reference, remaining refundable amount, item/quantity, reason, policy version, return evidence and prior refund history. Separate verified facts from customer assertions and AI summaries. Revalidate the proposal on approval/execution. If amount or scope changes, create a new proposal and obtain new confirmation/approval.

Introduce deterministic **review flags**, with recorded evidence and rule version: repeated requests for the same unit, existing dispute, unresolved previous refund, mismatched authenticated identity, unusual frequency or stale source data. A flag routes to review; it does not label someone a fraudster, deny a statutory right or change an amount. High return frequency is not itself proof of abuse.

**Do not adopt automatic approval tiers now.** They conflict with staff approval for every refund. A later merchant-authorized deterministic approval policy would be a distinct authorization model requiring explicit scope change, policy ownership, legal review and new tests. The model's confidence score must never grant permission. First measure whether the staff queue is actually the bottleneck.

**Proposed measurement:** median and upper-tail staff review time, rejected/stale proposals divided by reviewed proposals, overrides divided by flagged cases, and false-positive flags from an independently reviewed sample. Preserve separate categories for justified versus unnecessary handoffs; minimizing every escalation is the wrong target.

**Effort:** 1–2 days for evidence presentation and a few rules. No paid fraud service, model training or multi-tier autonomy engine.

### Gap 4 — Use language models for interpretation; use explicit choices and authoritative facts for consequential decisions

RapidFuzz is an MIT-licensed string-similarity library, not an intent classifier or an authorization mechanism. Its release history shows maintained 3.x releases. It can rank “oliv” near “olive”, but a high score does not identify which of two similar purchased items a customer means. [P code][S31] [P releases][S32]

**Adopt for product selection:**

- Search only the authenticated customer's eligible order items, not the whole catalogue or another customer's orders.
- Normalize text and optionally use RapidFuzz to retrieve candidate IDs. Preserve original wording for audit.
- For near-duplicates or weak evidence, present exact product/variant/quantity choices and capture the customer's authenticated selection. Do not silently select the highest score.
- Bind subsequent proposal and confirmation to the chosen canonical IDs. Selection is not payment approval; the existing proposal confirmation and staff approval remain required.
- Do not introduce an arbitrary similarity threshold as a security boundary. Tune only candidate-ranking behaviour on development examples.

**Adopt for return language:** distinguish “want to return”, “will send”, “have dispatched”, and “shop received”. An ambiguous “i send them back” gets one concrete question, such as “Have you already handed the parcel to the carrier?” The answer remains an assertion until matched to an authoritative source. A clear request for a person may trigger handoff without granting any monetary permission.

**Proposed test set:** ordinary spelling, missing character, transposition, colour variants, two identical items from different orders, negation, future/past/ambiguous tense, a prior staff interaction, and a direct current request for a person. Before implementation write expected candidate sets and state transitions. Acceptance: no incorrect item is silently selected; no phrase alone produces verified receipt; no request belonging to another customer is exposed. Report counts by category, not only a combined percentage.

**What not to do:** relax ownership or proposal checks to “trust the LLM”, add an embedding database for a handful of order items, or expand regular expressions indefinitely. The proposed structured choice addresses the underlying evidence gap more directly.

**Effort:** 1–2 days for item selection; 0.5–1 day for explicit return clarification. These are agent-behaviour changes and must wait until the current frozen trial allows them. New live development checks need predictions and an owner-run budget cap; none were executed here.

### Gap 5 — Separate human-facing presentation from the audit representation

`react-markdown` renders Markdown without requiring raw HTML injection and is MIT licensed. Its documentation warns that unsafe URL transforms, plugins or custom components can undo the default protections. [P][S33]

**Adopt:**

- Render a restricted Markdown subset; disable raw HTML and unneeded embedded content. Allow only intended URL schemes and approved policy-link destinations.
- Resolve a citation ID to a backend-controlled section title and the exact policy version that supported the answer. Preserve the raw citation in stored evidence. Unknown IDs must not become plausible-looking links.
- Show a short customer reference, product name, amount, currency and clear status. Retain internal IDs in the audit and a staff details view.
- Store canonical UTC timestamps; display the shop/customer timezone with an explicit zone label when needed. Policy deadlines use the configured business/jurisdiction timezone, not whatever the customer's browser happens to report.
- Show “AI assistant”, “waiting for staff”, “refund requested”, “refund pending”, and “refund completed” as different states derived from backend state. A polished sentence from the model cannot override the status.

**Proposed tests:** script/HTML payloads, disallowed URL schemes, unknown citation, old-policy citation after a policy update, midnight boundary and daylight-saving transition, pending provider outcome. In the user trial, ask participants to identify who has control and whether the refund is complete; record correct answers out of participants asked.

**Effort:** 0.5–1 day. This is a presentation correction, not a new assistant feature or a reason to repeat a frozen held-out run.

### Gap 6 — Real payments, real order data, privacy and operating responsibility

#### 6A. Payment-provider findings

| Provider | Verified public contract | What remains unresolved / recommendation |
|---|---|---|
| Stripe | Sandbox transactions do not move funds. Refunds have asynchronous outcomes and events. API v1 retries reuse the saved result, including some errors; keys may be pruned after at least 24 hours. Webhooks can repeat and arrive out of order. [P][S02] [P][S03] [P][S04] [P][S05] | Best first sandbox prototype if no actual merchant/provider is selected. Live methods, fees and account eligibility must be checked for the shop |
| Mercado Pago | Refund APIs require `X-Idempotency-Key`; the current Orders endpoint supports refund state and detects an in-progress refund. Payment-to-Orders migration changes endpoints and contracts. [P][S34] [P][S35] | Online-payment documentation contains inconsistent testing/retry wording; choose one product/version and verify the exact account setup before any request. Do not use Point documentation as a contract for ecommerce |
| Pagar.me | Core v5 exposes charge cancellation/refund with optional amount. Its general idempotency document explicitly discusses order creation, a 24-hour lifetime and five-minute sandbox lifetime. [P][S36] [P][S37] | Coverage of that guarantee for the v5 refund endpoint is **not documented** in the inspected sources. Do not assume it; require provider confirmation and isolated contract tests before choosing it |

**Proposed execution design — a local transaction plus an external workflow, not one cross-system transaction:**

1. In one PostgreSQL transaction, lock the relevant business records, authenticate actor/context, recheck policy/state/immutable approval, reserve the refundable balance, and insert one durable payment command. Enforce unique approval-to-operation mapping.
2. Store the exact provider account, original payment ID, amount, currency, canonical request hash and provider idempotency key. Derive those from trusted records, never free-form model output.
3. A worker sends that command using the same immutable request/key. Network work happens outside the database transaction. The model can request execution through the domain service but has neither provider credentials nor a generic money-moving tool.
4. Represent `queued`, `submitted`, `pending`, `succeeded`, `failed` and `unknown` separately. A timeout after sending is `unknown`, not proof of failure. Retain the reservation until the outcome is resolved.
5. Authenticate provider events and deduplicate by provider/account/event ID. Retrieve the provider object when necessary and apply only valid state transitions; event order or timestamp alone is not authority.
6. On retry, return the same local operation reference and current status. Return the same final receipt after confirmed completion. Never invent a completed receipt while status is unknown.
7. Reconcile unresolved local operations with provider records. Once the provider's idempotency retention may have expired, do not blindly resend even the same key; establish the existing outcome or route to an operator.

The outbox is a table of commands/events committed with local state. A small PostgreSQL worker is sufficient here; no separate messaging cluster is justified. This is a recommendation adapted from the dual-write problem and provider contracts, not a statement that those vendors implement this exact schema. [P pattern][S01]

**Cross-system authority:** choose one refund executor. If Shopify, a returns app or staff can also refund directly, local balance checks alone cannot guarantee a fresh global balance. Import external refunds, reconcile before approval where appropriate, define staff procedures and disable overlapping automation. AfterShip's Global-e integration guide explicitly warns that enabling automatic refunds in both systems can refund a shopper twice. [P][S38]

**Proposed failure tests:** timeout before provider acceptance; timeout after acceptance; worker crash before/after storing the provider ID; two workers; duplicate callback; older pending event after success; callback from the wrong account; invalid signature; two partial refunds competing for balance; refund through the merchant dashboard; insufficient provider balance; unsupported method; retry after key expiry; restoration from backup. Remove deduplication or the reservation in a controlled test and demonstrate that the corresponding test fails.

**Effort:** 6–10 days for one sandbox provider, a local worker, reconciliation and these tests. This is not an estimate for full production certification or several Brazilian payment methods.

#### 6B. Real data and identity

Borrow Shopify's explicit API permissions and Salesforce/Gorgias's customer-verification pattern, but keep identity enforcement in the backend. Model-visible email/name is not proof of identity. [P][S16] [P][S28] [P][S10]

Proposed minimum adapter: authenticated customer mapping, orders and line items, paid amounts and currency, existing refunds, delivery/return facts, source version and last refresh. Do not expose raw card data, login codes or provider credentials to the model. A source failure produces an explicit unavailable/stale state, not a guessed answer.

Use the pilot merchant's existing commerce platform. Medusa/Saleor are data-model references and possible test fixtures, not reasons to replace that shop's order system. A new commerce-platform migration would be a different project.

**Test:** cross-customer access, stale approval following an external refund, partial quantities, missing timezone, deleted/changed item and temporary upstream outage. **Effort:** 3–5 days for one integration, subject to credentials and merchant access.

#### 6C. Consumer law, privacy and AI disclosure

Before a real-shop pilot, select one market and have the policy reviewed. Keep discretionary goodwill, statutory withdrawal and defective-goods remedies distinct. This research has not resolved every exception, product category, cross-border case or local implementation of EU rules. [P law][S26] [P law][S27]

For personal data, GDPR requires purpose limitation, minimization, an appropriate lawful basis and processor/security/transfer arrangements as applicable. LGPD likewise includes necessity and rights concerning automated decisions. Neither an API privacy promise nor pseudonymous IDs alone establish compliance. [P law, 2016-04-27][S39] [P law, 2018-08-14, updated text][S40]

OpenAI's API data-controls page distinguishes abuse-monitoring retention from stored application state: `store=False` is not a blanket no-retention promise. Anthropic's commercial API retention page states deletion within 30 days with exceptions and separate agreements/features. Account, endpoint, model and feature-specific terms must be recorded rather than assumed. [P][S41] [P, 2026-07-01][S42]

EU AI Act Article 50(1) concerns informing people that they are interacting with AI, subject to its exception where obvious; the Commission says Article 50 applies from **2026-08-02**. Determine the shop/developer's provider/deployer roles and territorial scope rather than labeling every support chatbot a high-risk system. [P law, 2024-06-13][S43] [P official guidance][S44]

**Proposed technical baseline:** a data-flow inventory; minimal model-visible order fields; redaction before logs/export; short-lived ordinary traces with documented retention; access-controlled financial/audit evidence retained for the independently determined obligations; deletion/export procedures; clear AI notice and human route. A test name/email/address planted in irrelevant fields should not reach recorded model requests. Do not store passwords, full payment instruments or verification codes in prompts.

Also require a tested backup/restore, secret rotation procedure, monitored worker/reconciliation queue, authenticated staff access and a kill switch that stops new automated submissions while allowing outcomes of already-submitted refunds to be reconciled. These are proposed operational prerequisites, not a claim that the current local demo lacks every component.

**Language:** select the actual customers' language before a pilot. Translating the UI does not validate policy answers, dates, amounts or handoff detection in that language. Keep the current English-only claim until a separate development evaluation supports another language.

**Effort:** 1–2 days for an initial technical data inventory/redaction/disclosure baseline; professional legal review, production operations and a second-language evaluation are not included.

#### 6D. MCP is not an authorization system

MCP standardizes tool integration. Its security guidance prohibits token passthrough and addresses audience validation, confused-deputy attacks, session handling and server-side request forgery. The inspected security page is a **draft**: do not confuse it with a pinned stable implementation contract. [P][S45]

Do not add MCP merely to look current. Existing direct tools/services are adequate for one shop. If required by a real integration, the MCP server should call the same domain services with verified identity, limited scopes, approved destinations and separate credentials; never expose a generic refund API accepting arbitrary amounts. Test wrong token audience, wrong shop, forged session, replay and malicious callback URL. No MCP integration is recommended in the first pilot.

### Gap 7 — Public benchmarks and production metrics answer different questions

The original tau-bench and tau2-bench test tool-using customer-service agents; tau2's dual-control contribution particularly concerns the telecom setting. Retail availability does not mean all retail tasks share those telecom mechanics. Their public repository has evolved beyond the original paper, so pin an exact release/commit, domain, policy and simulator. [P original papers][S46] [P code][S47]

**Public benchmark recommendation:** after the release, make one isolated retail adapter experiment only if it answers a clear question about general conversational/tool-use ability. Do not weaken the product's customer-button/staff-approval semantics to match a benchmark. If its workflow and tools differ, report that as a benchmark-specific agent configuration, not a direct score for the deployed refund product. Public tasks may have been seen by model developers and are not equivalent to your own fresh held-out set.

Budgeted pilot proposal: preselect a small development sample before looking at results; run free fixture/adapter checks first; estimate token usage; let the owner run with an initial **$5 hard cap** covering agent, simulator and any judge. Report completed tasks/attempts and any budget truncation. This is a proposed cap, not a measured cost or assurance it will cover a full benchmark. Estimate 2–4 days for a trustworthy adapter and reporting; defer it behind customer-path improvements.

LLM simulators and judges require separate validation. UserProxyBench reports that changing the simulator changes agent scores and that successful episodes can still violate the simulator's role. Anthropic's engineering guidance recommends combining programmatic grading, transcript inspection and human calibration. [P research, 2026-09-29][S48] [P engineering, 2026-01-09][S49]

**Adopt production metrics before another leaderboard score:**

| Metric | Proposed definition | Failure caught |
|---|---|---|
| Confirmed resolution | Explicitly confirmed resolved cases / cases asked for confirmation; separately report response coverage | Treating silence as satisfaction |
| Repeat contact | Same-customer, same-issue recontacts within a predeclared window / resolved cases with a complete follow-up window | Premature closure; do not count recent cases with incomplete follow-up as successes |
| Handoff quality | Appropriate handoffs and missed/unnecessary handoffs from reviewed cases, separately | Optimizing away necessary escalation |
| Human response time | Median/p95 from handoff request to first substantive staff response, with count and business-hours convention | Customers left waiting after nominal handoff |
| Staff effort | Observed review/handling time per case, with sample size | Automation that shifts work rather than reducing it |
| Payment uncertainty | Unknown/pending operations by age; reconciliation mismatches / operations checked | Claiming payment success on timeout |
| Satisfaction | Positive responses / survey responses plus survey response rate | Selection bias hidden by a single CSAT percentage |
| Policy communication | Missing/incorrect citations and misleading status claims / audited conversations | Correct ledger state with poor or false communication |

Do not equate a vendor's billable outcome with independently confirmed resolution. Fin's pricing definition includes customer confirmation, lack of further questions, or completion of a Procedure, including handoffs. [P commercial pricing definition][S50]

Start with existing PostgreSQL events and a reproducible local report. Use pseudonymous case IDs and version identifiers. If navigating many traces becomes a measured problem, adopt **one** tracing product, preferably the MIT core of Langfuse for this project's licensing preference; keep financial audit records authoritative in PostgreSQL. Langfuse has a free Cloud tier with limits, but adding another data processor requires a deliberate privacy decision. Phoenix is an alternative with a materially different licence, not an interchangeable MIT package. [P][S51] [P][S52]

OpenTelemetry GenAI conventions provide shared vocabulary for traces; the conventions now have a dedicated repository. Pin convention versions and do not automatically export raw prompt content. Inspect and promptfoo are viable evaluation tools, but migrating an already functional custom evaluator would not solve missing human validation or payment reconciliation. [P][S53] [P][S54] [P][S55]

**Measurement discipline:** retain denominators, invalid simulator cases and unresolved outcomes; use scenario/customer-level grouping for repeated attempts and paired comparisons. Write follow-up windows and success definitions before measurement. No expected gain in resolution, cost or staff time is claimed as measured in this report.

## 3. Tool and service register

This register covers researched options, not a new bill of materials. “$0 local” means no software licence fee for the stated permitted use; it does not include hardware, electricity, administration, model calls or third-party services. Public releases indicate maintenance activity, not a security guarantee. Observed versions are evidence snapshots, not instructions to upgrade.

### Communication, commerce and provider options

| Tool/service | Role | Licence / cost | Maturity evidence and decision |
|---|---|---|---|
| Chatwoot CE | Shared inbox and human chat | MIT CE; $0 self-hosted; enterprise separate; Cloud APIs paid | Chatwoot team; release 4.19.1 dated 2026-10-24 visible in history. **Adopt for later pilot**, 3–5 days. [P][S11] [P][S12] [P][S56] |
| Zammad | Full helpdesk | AGPLv3; no self-hosted licence fee, hosting/support extra | Zammad organization/foundation; public 7.2 and security releases, including 7.2.2 on 2026-10-08. Valid alternative, but **do not integrate both**. [P][S57] [P][S58] |
| FreeScout | Shared mailbox/helpdesk | AGPLv3 core; API/webhooks distributed as a paid module; current purchase price not established in retrieved pages | FreeScout project; 1.8.250 and prior releases visible. Better aligned to mailbox-first support than this proposed chat continuation. [P][S59] [P][S60] [P][S76] |
| Shopify Admin API | Merchant orders/returns | Commercial platform/API terms; merchant plan and scopes required; not a free self-hosted backend | Shopify versioned API, examined 2026-10. Use only if the shop uses Shopify. [P][S16] [P][S17] |
| Medusa | Open-core commerce reference | MIT core; identified enterprise/RBAC material commercial; $0 core locally | MedusaJS; v2.22.4 shown in docs and public release history. Borrow model, not migrate. [P][S19] [P][S61] |
| Saleor | Commerce and payment-app reference | BSD-3-Clause core; $0 local core, hosted service separate | Saleor Commerce; documented stable 3.x line and release history. Borrow granted-refund/asynchronous model. [P][S20] [P][S62] |
| Stripe | Refund sandbox/provider | Commercial service; sandbox moves no money; live fees depend on country/method | Versioned API and documented test/error/event contracts. **First prototype if no merchant is chosen**, 6–10 days including execution safety. [P][S02] [P][S03] [P][S05] |
| Mercado Pago | Brazilian payment provider | Commercial account/API; testing depends on selected product/credentials; live fees not estimated | Current Orders migration and reference docs; inconsistencies remain. Prefer only when actual shop uses it and exact contract is verified. [P][S34] [P][S35] |
| Pagar.me | Brazilian payment provider | Commercial account; sandbox documented; refund contract needs confirmation | Stone/Pagar.me core v5; general idempotency is documented for order creation. **Do not select based on assumed refund idempotency**. [P][S36] [P][S37] |

### Agent, presentation, evaluation and tracing components

| Tool/project | Role | Licence / cost | Maturity evidence and decision |
|---|---|---|---|
| LangGraph | Conversation routing/persistence | MIT library, $0 locally; hosted services separate | LangChain organization, public 1.x releases. Already present; no migration. Interrupts do not replace authorization. [P][S15] [P][S63] |
| RapidFuzz | Candidate text matching | MIT, $0 | Maintainer Max Bachmann; public 3.14.x releases. Optional 0.5 day within item-selection work. [P][S31] [P][S32] |
| react-markdown | Safe-default Markdown rendering | MIT, $0 | remark/unified ecosystem, public changelog and security guidance. Adopt restricted configuration, within 0.5–1 day UI work. [P][S33] |
| Langfuse | LLM traces/evaluation UI | MIT except `ee`; $0 core self-hosted. Cloud Hobby: 50k units/month, 30-day access, two users at access date | Langfuse team; public releases, now associated with ClickHouse in official site. Optional 1–2 days later; do not add for appearance. [P][S51] [P][S64] |
| Arize Phoenix | Tracing/evaluation | **Elastic License 2.0**, not MIT/Apache; royalty-free subject to limits, including restrictions on offering it as a managed service | Arize AI; active multi-package release history. Alternative, not alongside Langfuse. Review intended use under licence. [P][S52] [P][S65] |
| OpenTelemetry GenAI conventions | Trace vocabulary | Apache-2.0 repository; no licence fee; storage/export cost separate | OpenTelemetry maintainers, dedicated GenAI repository/changelog. Use selected fields/version; not a new service. [P][S53] |
| tau-bench | Original public agent benchmark | MIT code repository; model/simulator calls cost extra | Sierra Research, original 2024 paper; historical benchmark. Not a payment safety certification. [P][S46] [P][S66] |
| tau2-bench / current tau repository | Public retail/airline/telecom benchmark family | MIT code; model calls extra | Sierra Research; 2025 paper and evolving repository with 2026 additions. Pin version; optional 2–4 day adapter after release. [P][S46] [P][S47] |
| Inspect AI | Evaluation framework | MIT, $0 framework; providers charged separately | UK AI Security Institute; 0.3.288 visible on 2026-11-07. Do not migrate existing harness without a specific missing capability. [P][S54] |
| promptfoo | Evaluations and adversarial tests | MIT core; hosted/enterprise/model services separate | Public 0.125.x releases; repository states project is now part of OpenAI. Optional targeted integration, not harness replacement. [P][S55] |
| MCP | Tool protocol/security specification | MIT specification repository; implementation-specific costs | Public versioned specification; security page examined is draft. No integration needed for first pilot. [P][S45] [P][S67] |
| OpenAI Responses API / Anthropic API | Existing model providers | Commercial API terms, usage charges; no model calls made here | Official endpoint/data-retention documentation. Retain adapters, verify selected model/account terms before real customer data. [P][S41] [P][S42] |

### Commercial systems examined for mechanisms, not recommended purchases

Commercial service terms apply to these products; no open-source implementation licence was established. Their internal refund-engine release history and maintainers are generally **not documented** publicly. The vendor operates the service; feature documentation or a marketing page is not an independently audited maturity rating.

| Service | What was examined | Cost evidence | Evidence / verdict |
|---|---|---|---|
| Intercom Fin | Human input, continuation, outcome definition | From $0.99 per outcome; helpdesk seats and minimum commitments depend on arrangement | HITL feature examined is beta. Borrow UX, not the financial authority model. [P][S06] [P][S50] |
| Sierra | Agent SDK, skills/guardrails, simulations | No reliable public quote established in examined sources | Product narrative only for internals. Do not purchase for this project. [M][S29] |
| Decagon | Agent Operating Procedures | No reliable public quote established | Hybrid workflow narrative; internal transactional guarantees not documented. Borrow explicit procedures only. [M][S30] |
| Gorgias | Verified order self-service and request creation | Subscription required for examined feature; total suitable-plan cost not established from retrieved pricing | Feature-specific docs, not blanket autonomous-refund proof. Borrow identity/request separation. [P][S10] [M pricing page][S68] |
| Zendesk AI agents | Conversation events/escalation | Suite Team displayed $55/agent/month billed annually; full AI usage cost is not established by that base price | Versioned public API; private payment mechanism not documented. No new purchase. [P][S07] [P pricing][S69] |
| Salesforce Agentforce | Customer verification and action filters | $500/100k Flex Credits displayed; not a complete implementation quote, other licences/consumption apply | Documented example is legacy builder. No migration into Salesforce. [P][S28] [P pricing][S70] |
| Ada | Structured Playbooks and handoffs | No reliable suitable-plan quote established | Documentation distinguishes current Playbooks from legacy forms. Borrow explicit state/steps. [P][S08] [P][S09] |
| Amazon returns | Eligible Refund at First Scan | Marketplace-specific seller/return arrangements, not a standalone free API | Official staff answer describes feature, not internal risk engine. No integration proposed. [P][S22] |
| Loop Returns | Return outcomes and processing triggers | Returns plan from $340/month; Checkout+ free offer has eligibility conditions, not a universal free tier | Public policy documentation; commercial platform. Borrow lifecycle; defer purchase. [P][S21] [P pricing][S71] |
| Happy Returns | Physical item verification/drop-off | Merchant/network contract; quote not established | Marketing describes process, not accuracy/guarantee. Carrier/physical operations are outside local prototype. [M][S23] |
| Narvar | Return rules, first scan and status communication | Quote not established | Public overview is vendor claims; fraud scoring internals not documented. No purchase. [M][S24] |
| AfterShip Returns | Refund triggers and integrations | Premium from $99/month displayed; usage, tracking/labels and billing conditions matter; API/auto-refund plan limits apply | Detailed docs, with unresolved conflicting workflow wording. Borrow state model; no parallel executor. [P][S25] [P pricing][S72] |

## 4. Contradictions and unresolved public-source questions

### Contradictions or distinctions that must not be flattened

1. **AfterShip workflow changes:** the same custom-workflow article says an inactive workflow prevents automatic action, then gives another example in which a return still auto-refunds after the workflow is disabled because it was active at creation. The examples may refer to different mechanisms, but the public wording is not sufficiently clear. Ask support and test the selected mechanism before relying on cancellation semantics. **Do not infer which description wins.** [P][S73]
2. **Mercado Pago test credentials and retries:** a current Checkout Pro refund reference lists no support for test credentials, while a current order-creation guide explicitly describes a Test Access Token. The refund reference also gives broad new-key advice on a reused-key error, while migration guidance distinguishes a new operation from a retry. Pin product/API/account and obtain confirmation; never rotate a key after an ambiguous monetary outcome just to get past an error. [P][S34] [P][S74] [P][S35]
3. **Pagar.me versus Stripe errors:** Pagar.me's order-creation idempotency guide says keys are not stored for certain errors, whereas Stripe v1 documents saved results including 500 after execution starts. These are different contracts and scopes, not a universal rule to copy into every adapter. [P][S37] [P][S02]
4. **Phoenix terminology versus licence:** its README uses open-source language, but the actual licence is ELv2 with managed-service restrictions. Use the licence terms, not the marketing label, when deciding reuse. [P][S52]
5. **Chatwoot free versus free:** self-hosted CE retains APIs; the free Cloud tier does not. CE also lacks some features that older paid-plan descriptions may group together. Use the current self-hosted feature table for the selected edition. [P][S11] [P][S12]
6. **Physical receipt versus legal withdrawal:** a merchant's configurable received-only rule is not proof that it is lawful for every jurisdiction. EU dispatch evidence and Brazilian withdrawal rules must be evaluated separately. [P law][S26] [P law][S27]
7. **Older LGPD reproductions:** an older government-hosted PDF includes natural-person review wording that differs from the updated legislature text of Article 20. Use the updated legal text; keeping human review is still this project's design choice, not a claim that this exact older wording is current law. [P][S40] [P historical reproduction][S75]

### Questions public sources cannot answer for this project

- Which real shop, country, product categories, payment methods, commerce platform and helpdesk are in scope?
- What are the legally reviewed rules for withdrawal, defects, shipping fees, partial orders, exceptions and evidence in that shop's jurisdiction?
- Which provider account and exact API version can be tested without moving money? What idempotency guarantees cover **refunds**, not only payment/order creation?
- How long can provider outcomes remain unknown, and what operational recovery path applies after key expiry?
- Can staff or another integration issue refunds outside this service? Who is the single business authority and how are external effects imported?
- What carrier/warehouse signals actually exist, and do they identify a package, an item, its condition, or merely a label?
- Which Chatwoot edition/version and authentication setup will be deployed? Is its resource/maintenance cost acceptable on the owner's machine?
- Which data fields will reach each model, trace processor and backup, under which legal basis and retention/transfer terms?
- What do actual users misunderstand, how long do staff approvals take, and how many repeat contacts occur? No public vendor number answers these questions for this shop.
- What internal database constraints and failure-recovery procedures do Sierra, Decagon, Fin, Ada and Zendesk use for refunds? **Not documented in the inspected public sources.** Their absence from public documentation cannot establish an advantage over them.
- What is the real cost/quality benefit of any proposed integration? **Not measured.** The report proposes tests; it does not report gains.

## 5. Adoption sequence and instructions for the implementation reviewer

1. Re-read current `AGENTS.md`, `docs/plan.md` and trial documents. Check which gaps still exist. Do not undo concurrent work or treat the November 6 review as current state.
2. Finish the current user trial according to its frozen protocol. Presentation-only corrections can be considered separately; do not change agent behaviour mid-comparison without recording the change.
3. Close small observed UX problems. Preserve internal IDs/citations and evaluated behaviour while improving rendering.
4. Choose one potential shop and establish policy, identity, real data and staff responsibilities. If no shop is selected, stop at a local synthetic pilot rather than building multiple connectors.
5. Add one human continuation channel and a minimal return lifecycle. Keep every refund staff-approved.
6. Build the local payment workflow with a fake provider and deterministic failures first; only then validate one provider sandbox. Read a full logged request and confirm that no irrelevant personal data or credentials are sent.
7. Add operational metrics and test restoration/reconciliation. A later limited pilot starts with humans reviewing decisions and the ability to stop new submissions.
8. Consider public benchmarks, provider citation features, carrier labels or automatic approval policies only after measured evidence identifies the next bottleneck. Each is a separate scope decision, not a prerequisite for the portfolio post.

No recommendation here authorizes paid model calls, real refunds, public deployment or a commit/push. The owner runs paid commands after a written question, predictions and budget cap. Any plan change must follow the frozen plan's evidence and dated-change rule.

## 6. Sources, grouped by type

**Date convention:** every source below was accessed 2026-11-07. Unless a publication date is explicitly written, its date is **access 2026-11-07; publication/update date not reliably established**. This avoids inventing dates from search-engine crawl labels. Repo versions are snapshots, not a complete maintenance audit.

### Primary: financial APIs and architecture

- [S01 — AWS transactional outbox pattern][S01]. P, architecture guidance; adapted here without recommending AWS infrastructure.
- [S02 — Stripe idempotent requests][S02]. P, API v1/v2 distinctions and key lifetime.
- [S03 — Stripe refunds][S03]. P, statuses/events, pending balance and refund handling.
- [S04 — Stripe webhooks][S04]. P, event delivery and processing.
- [S05 — Stripe testing][S05]. P, sandbox transactions.
- [S34 — Mercado Pago Checkout Pro refund reference][S34]. P, selected Orders endpoint.
- [S35 — Mercado Pago migration from Payments to Orders][S35]. P, product-specific migration.
- [S36 — Pagar.me cancel charge, core v5][S36]. P, refund/cancellation endpoint.
- [S37 — Pagar.me idempotency][S37]. P, explicitly order-creation scope.
- [S74 — Mercado Pago Checkout Pro order creation][S74]. P; comparison with S34 exposes testing ambiguity.

### Primary: service, returns and integration documentation

- [S06 — Fin Human in the Loop][S06]. P; page displayed updated today; beta status recorded.
- [S07 — Zendesk AI Agents event types][S07]. P.
- [S08 — Ada Playbooks][S08]; [S09 — Ada handoff management][S09]. P.
- [S10 — Gorgias Order Management][S10]. P, updated **2026-01-23**.
- [S11 — Chatwoot self-hosted pricing/feature table][S11]; [S12 — Cloud API/webhook change][S12]; [S13 — message API][S13]; [S14 — CE/enterprise licensing][S14]. P; S14 dated **2023-04-17**, current packaging cross-checked against S11.
- [S16 — Shopify returnRequest][S16]; [S17 — returnProcess][S17]. P, API **2026-10** at access.
- [S18 — Medusa order events][S18]; [S19 — payment workflow][S19]. P.
- [S20 — Saleor transaction events][S20]. P.
- [S21 — Loop return policy settings][S21]. P.
- [S22 — Amazon Refund at First Scan explanation][S22]. P only for the identifiable **Amazon staff reply**, not seller comments.
- [S25 — AfterShip auto-refund rules][S25]; [S38 — Global-e integration][S38]; [S73 — custom return workflows][S73]. P.
- [S28 — Salesforce customer verification][S28]. P; specifically legacy builder.
- [S15 — LangGraph interrupts][S15]. P, replay/idempotency warnings.
- [S45 — MCP security best practices][S45]. P, **draft** at access.

### Primary: law and data terms

- [S26 — EU Consumer Rights Directive 2011/83/EU][S26]. P law, **2011-10-25**, particularly Articles 9, 11, 13, 14 and 16; local application still needs review.
- [S27 — Brazilian Consumer Defence Code, Article 49][S27]. P law, **1990-09-11**, compiled text.
- [S39 — GDPR][S39]. P law, **2016-04-27**, relevant provisions include Articles 5, 6, 22, 28, 32 and international transfers.
- [S40 — LGPD updated legislature text][S40]. P law, **2018-08-14**, with subsequent amendments reflected.
- [S43 — EU AI Act][S43]. P law, **2024-06-13**, Article 50; [S44 — Commission Article 50 FAQ][S44], P official guidance confirming application from **2026-08-02**. The legal text controls where a FAQ cross-reference is imprecise.
- [S41 — OpenAI API data controls][S41]. P, account/endpoint/feature-dependent retention.
- [S42 — Anthropic commercial data retention][S42]. P, **2026-07-01**, exceptions included.
- [S75 — older government-hosted LGPD reproduction][S75]. P historical reproduction, used only to identify wording that must not override the updated law.

### Primary: code, licences, releases and research

- [S31 — RapidFuzz code/licence][S31]; [S32 — releases][S32]. P.
- [S33 — react-markdown code/licence/security notes][S33]. P.
- [S46 — tau2 paper][S46], **2025-06-09**; [S66 — original tau-bench repository][S66], original research line **2024**; [S47 — evolving tau2 repository][S47]. P.
- [S48 — UserProxyBench][S48]. P paper, **2026-09-29**.
- [S49 — Anthropic agent evaluation engineering article][S49]. P, **2026-01-09**; experience report, not independent product comparison.
- [S51 — Langfuse code/licence][S51]; [S64 — current pricing][S64]. P.
- [S52 — Phoenix licence][S52]; [S65 — code/releases][S65]. P.
- [S53 — OpenTelemetry GenAI conventions repository][S53]. P, Apache-2.0.
- [S54 — Inspect code/licence][S54]; [release history](https://github.com/UKGovernmentBEIS/inspect_ai/releases). P.
- [S55 — promptfoo code/licence][S55]; [release history](https://github.com/promptfoo/promptfoo/releases). P.
- [S56 — Chatwoot release history][S56]. P.
- [S57 — Zammad licence statement][S57]; [S58 — releases][S58]. P.
- [S59 — FreeScout code/licence/releases][S59]; [S60 — API/webhook module][S60]; [S76 — module catalogue and purchase terms][S76]. P; numerical module price not established.
- [S61 — Medusa code/licence][S61]; [release history](https://github.com/medusajs/medusa/releases). P.
- [S62 — Saleor code/licence][S62]; [release history](https://github.com/saleor/saleor/releases). P.
- [S63 — LangGraph code/licence][S63]; [release history](https://github.com/langchain-ai/langgraph/releases). P.
- [S67 — MCP specification/licence repository][S67]. P.

### Vendor marketing and commercial terms

- [S23 — Happy Returns verification description][S23]. M.
- [S24 — Narvar Return overview][S24]. M despite being hosted in its support site; unqualified outcome percentages were not used.
- [S29 — Sierra Agent SDK][S29]. M.
- [S30 — Decagon AOP description][S30]. M.
- [S50 — Intercom pricing/outcome definition][S50], [S68 — Gorgias pricing page][S68], [S69 — Zendesk pricing][S69], [S70 — Salesforce pricing][S70], [S71 — Loop pricing][S71], [S72 — AfterShip pricing][S72]. Vendor commercial terms, primary only for the displayed offers/definitions; not evidence of actual savings.

No secondary analysis is relied on for a mechanism, licence or legal claim. No vendor savings percentage was transferred to this project.

[S01]: https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html
[S02]: https://docs.stripe.com/api/idempotent_requests
[S03]: https://docs.stripe.com/refunds
[S04]: https://docs.stripe.com/webhooks
[S05]: https://docs.stripe.com/testing
[S06]: https://www.intercom.com/help/en/articles/16198358-ask-a-teammate-for-help-with-fin-s-replies-human-in-the-loop
[S07]: https://developer.zendesk.com/documentation/ai-agents/chat/event-type/
[S08]: https://docs.ada.cx/docs/automation/playbooks
[S09]: https://docs.ada.cx/docs/handoffs/handoff-management
[S10]: https://helpcenter.gorgias.com/en-US/order-management-101-81861
[S11]: https://www.chatwoot.com/pricing/self-hosted-plans
[S12]: https://www.chatwoot.com/blog/updating-api-and-webhook-access-on-chatwoot-cloud
[S13]: https://developers.chatwoot.com/api-reference/messages/create-new-message
[S14]: https://app.chatwoot.com/hc/user-guide/articles/1677776492-enterprise-edition
[S15]: https://docs.langchain.com/oss/python/langgraph/interrupts
[S16]: https://shopify.dev/docs/api/admin-graphql/2026-10/mutations/returnRequest
[S17]: https://shopify.dev/docs/api/admin-graphql/2026-10/mutations/returnProcess
[S18]: https://docs.medusajs.com/resources/references/order/events
[S19]: https://docs.medusajs.com/resources/commerce-modules/payment/payment-flow
[S20]: https://docs.saleor.io/developer/extending/webhooks/synchronous-events/transaction
[S21]: https://help.loopreturns.com/en/articles/1917249
[S22]: https://sellercentral.amazon.com/seller-forums/discussions/t/7badcd9e-06ad-49b2-a626-51adaff8724f
[S23]: https://happyreturns.com/non-consolidated-returns
[S24]: https://support.narvar.com/hc/en-us/articles/11307520101651-Narvar-Return-Overview
[S25]: https://support.aftership.com/en/returns/articles/15389451-set-up-automation-rules-for-auto-refunds
[S26]: https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32011L0083
[S27]: https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm
[S28]: https://help.salesforce.com/s/articleView?id=ai.service_agentforce_customer_verification.htm&language=en_US&type=5
[S29]: https://sierra.ai/product/agent-sdk
[S30]: https://decagon.ai/blog/from-sops-to-agent-operating-procedures
[S31]: https://github.com/rapidfuzz/RapidFuzz
[S32]: https://github.com/rapidfuzz/RapidFuzz/releases
[S33]: https://github.com/remarkjs/react-markdown
[S34]: https://www.mercadopago.com.br/developers/en/reference/online-payments/checkout-pro/refund-order/post
[S35]: https://www.mercadopago.com.br/developers/en/docs/checkout-api-orders/resources/migrate-payments-to-orders
[S36]: https://docs.pagar.me/reference/cancelar-cobran%C3%A7a
[S37]: https://docs.pagar.me/docs/o-que-%C3%A9
[S38]: https://support.aftership.com/en/returns/articles/16953825-set-up-global-e-returns-for-shopify
[S39]: https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng
[S40]: https://www2.camara.leg.br/legin/fed/lei/2018/lei-13709-14-agosto-2018-787077-normaatualizada-pl.html
[S41]: https://developers.openai.com/api/docs/guides/your-data
[S42]: https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data
[S43]: https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng
[S44]: https://digital-strategy.ec.europa.eu/en/faqs/transparency-obligations-under-article-50-ai-act
[S45]: https://modelcontextprotocol.io/docs/draft/tutorials/security/security_best_practices
[S46]: https://arxiv.org/abs/2506.07982
[S47]: https://github.com/sierra-research/tau2-bench
[S48]: https://arxiv.org/abs/2609.38043
[S49]: https://www.anthropic.com/research/demystifying-evals-for-ai-agents
[S50]: https://www.intercom.com/pricing
[S51]: https://github.com/langfuse/langfuse
[S52]: https://github.com/Arize-ai/phoenix/blob/main/LICENSE
[S53]: https://github.com/open-telemetry/semantic-conventions-genai
[S54]: https://github.com/UKGovernmentBEIS/inspect_ai
[S55]: https://github.com/promptfoo/promptfoo
[S56]: https://github.com/chatwoot/chatwoot/releases
[S57]: https://support.zammad.com/help/en-us/59-lizenz/35-gibt-es-eine-lizenzgebuhr-fur-die-nutzung-von-zammad
[S58]: https://zammad.com/en/product/releases
[S59]: https://github.com/freescout-help-desk/freescout
[S60]: https://freescout.net/module/api-webhooks/
[S61]: https://github.com/medusajs/medusa
[S62]: https://github.com/saleor/saleor
[S63]: https://github.com/langchain-ai/langgraph
[S64]: https://langfuse.com/pricing
[S65]: https://github.com/Arize-ai/phoenix/releases
[S66]: https://github.com/sierra-research/tau-bench
[S67]: https://github.com/modelcontextprotocol/modelcontextprotocol
[S68]: https://www.gorgias.com/pricing
[S69]: https://www.zendesk.com/pricing/
[S70]: https://www.salesforce.com/agentforce/pricing/
[S71]: https://www.loopreturns.com/pricing/
[S72]: https://www.aftership.com/pricing/returns
[S73]: https://support.aftership.com/en/returns/articles/15653210-how-to-set-up-custom-return-workflows
[S74]: https://www.mercadopago.com.br/developers/en/docs/checkout-pro-orders/create-order?scope=prod
[S75]: https://www.gov.br/mj/pt-br/assuntos/sua-protecao/sedigi/Lei13709.pdf
[S76]: https://freescout.net/modules/
