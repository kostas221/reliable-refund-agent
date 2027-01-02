-- Two-phase asynchronous payment reconciliation:
--   1. External settlement columns on refund_operations (pending -> submitted -> succeeded | failed) while keeping
--      committed financial figures (amount_minor, currency, payment_id, approval_id, receipt) immutable.
--   2. Transactional payment_outbox written in the same ACID transaction as refund_operations and ledger_lines,
--      eliminating the dual-write failure mode between the database and an external payment processor (e.g., Stripe).
--   3. Append-only payment_webhook_events log for exact-once, replay-safe signed webhook processing.

ALTER TABLE refund_operations
    ADD COLUMN external_status text NOT NULL DEFAULT 'pending'
        CHECK (external_status IN ('pending', 'submitted', 'succeeded', 'failed')),
    ADD COLUMN external_refund_id text UNIQUE,
    ADD COLUMN settled_at timestamptz,
    ADD COLUMN external_error text;

-- Application role advances external reconciliation state only; financial columns remain immutable.
GRANT UPDATE (external_status, external_refund_id, settled_at, external_error)
    ON refund_operations TO refund_app;

CREATE TABLE payment_outbox (
    id text PRIMARY KEY,
    operation_id text NOT NULL UNIQUE REFERENCES refund_operations (id),
    proposal_id text NOT NULL UNIQUE REFERENCES proposals (id),
    idempotency_key text NOT NULL UNIQUE,
    payment_id text NOT NULL REFERENCES payments (id),
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    currency char(3) NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'submitted', 'succeeded', 'failed')),
    external_refund_id text UNIQUE,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    created_at timestamptz NOT NULL,
    dispatched_at timestamptz,
    settled_at timestamptz,
    claimed_until timestamptz,
    claimed_by text,
    last_error text
);

CREATE INDEX payment_outbox_pending
    ON payment_outbox (created_at, id)
    WHERE status = 'pending';

-- Application inserts outbox entries with committed refunds and updates dispatch/settlement state only;
-- it cannot delete rows or alter amount_minor, currency, payment_id, operation_id, or idempotency_key.
GRANT SELECT, INSERT ON payment_outbox TO refund_app;
GRANT UPDATE (status, external_refund_id, attempts, dispatched_at, settled_at, claimed_until, claimed_by, last_error)
    ON payment_outbox TO refund_app;

CREATE TABLE payment_webhook_events (
    event_id text PRIMARY KEY,
    provider text NOT NULL,
    event_type text NOT NULL,
    external_refund_id text,
    operation_id text REFERENCES refund_operations (id),
    received_at timestamptz NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('applied', 'ignored_terminal', 'unmatched'))
);

-- Append-only deduplication log: verified webhook IDs are recorded once and never modified or removed.
GRANT SELECT, INSERT ON payment_webhook_events TO refund_app;
