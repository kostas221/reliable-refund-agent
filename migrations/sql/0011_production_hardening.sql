-- Multi-instance production hardening:
--   1. Leasing columns on agent_notices so multiple workers claim notices via FOR UPDATE SKIP LOCKED without duplicate
--      LLM calls, while a crashed worker's lease expires automatically.
--   2. Atomic fixed-window rate_limits table shared across instances for sign-in and customer chat doors.
--   3. In-flight model_spend_reservations so concurrent workers enforce one shared USD budget cap in PostgreSQL.

ALTER TABLE agent_notices
    ADD COLUMN claimed_until timestamptz,
    ADD COLUMN claimed_by text;

CREATE INDEX agent_notices_claimable
    ON agent_notices (created_at, id)
    WHERE delivered_at IS NULL;

-- The application may claim/release a notice lease, but still cannot delete notices or alter their subject.
GRANT UPDATE (claimed_until, claimed_by) ON agent_notices TO refund_app;

CREATE TABLE rate_limits (
    bucket text NOT NULL,
    key text NOT NULL,
    window_start bigint NOT NULL,
    hits integer NOT NULL CHECK (hits >= 1),
    PRIMARY KEY (bucket, key, window_start)
);

CREATE INDEX rate_limits_bucket_window ON rate_limits (bucket, window_start);

-- The application increments counters atomically and prunes expired windows.
GRANT SELECT, INSERT, DELETE ON rate_limits TO refund_app;
GRANT UPDATE (hits) ON rate_limits TO refund_app;

CREATE TABLE model_spend_reservations (
    id text PRIMARY KEY,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    worst_case_usd numeric(12, 8) NOT NULL CHECK (worst_case_usd >= 0),
    settled_at timestamptz
);

CREATE INDEX model_spend_reservations_active
    ON model_spend_reservations (expires_at)
    WHERE settled_at IS NULL;

-- The application can insert a reservation and settle it once, but never lower its amount, alter its expiry, or delete it.
GRANT SELECT, INSERT ON model_spend_reservations TO refund_app;
GRANT UPDATE (settled_at) ON model_spend_reservations TO refund_app;
