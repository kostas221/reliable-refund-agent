"""The schema accepts every development fixture and refuses what the application role must never do."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from refund_agent.fixtures import seed
from refund_agent.policy import load_policy
from refund_agent.scenarios import load_split, policy_for

POLICY = load_policy()
DEVELOPMENT = {s.id: s for s in load_split("development")}
SCENARIOS = {s.id: s for s in (*load_split("development"), *load_split("held_out"))}


@pytest.mark.parametrize("scenario_id", sorted(SCENARIOS))
def test_every_fixture_loads_under_all_constraints(db, scenario_id):
    scenario = SCENARIOS[scenario_id]
    seed(db("owner"), scenario, policy_for([scenario]))
    with db("app").connect() as conn:
        units = conn.execute(text("SELECT count(*) FROM order_units")).scalar_one()
        sources = conn.execute(text("SELECT DISTINCT source FROM orders")).scalars().all()
    assert units == sum(len(o.units) for o in scenario.fixture.orders)
    # An order is marked by where it comes from: held-out orders and their development copies (D11 to D30) copy Olist.
    from_olist = any(o.olist_order for o in scenario.fixture.orders)
    assert sources == ["olist" if from_olist else "synthetic"]
    assert from_olist == (scenario.split == "held_out" or scenario.derived_from is not None)


@pytest.mark.parametrize(
    ("statement", "error"),
    [
        (
            "INSERT INTO orders (id, customer_id, status, purchased_at, source) "
            "VALUES ('x', 'd03-caio', 'delivered', now(), 'synthetic')",
            "permission denied",
        ),
        ("UPDATE order_units SET paid_minor = 1", "permission denied"),
        ("UPDATE proposals SET amount_minor = 1", "permission denied"),
        ("DELETE FROM proposals", "permission denied"),
        ("DELETE FROM proposal_units", "permission denied"),
        ("UPDATE refund_operations SET amount_minor = 1", "permission denied"),
        ("DELETE FROM ledger_lines", "permission denied"),
        ("UPDATE audit_events SET outcome = 'committed'", "permission denied"),
        ("DELETE FROM audit_events", "permission denied"),
        # Units cannot be added to a proposal created by another transaction (here, the loaded history).
        (
            "INSERT INTO proposal_units (proposal_id, order_unit_id, amount_minor) "
            "VALUES ('d03-r1', 'd03-o1-u3', 3324)",
            "only in the transaction that created the proposal",
        ),
        # The creating transaction is set by the database, never by the application.
        (
            "INSERT INTO proposals (id, request_key, request_hash, conversation_id, customer_id, order_id, "
            "amount_minor, currency, policy_version, policy_hash, order_material_version, status, created_at, "
            "expires_at, content_hash, created_xact) VALUES ('p', 'k', 'h', 'd03-caio-history', 'd03-caio', "
            "'d03-o1', 0, 'BRL', 'v1', 'h', 1, 'cancelled', now(), now(), 'h', pg_current_xact_id())",
            "permission denied",
        ),
        # Sign-in: the application checks passwords and records sessions, but cannot change who someone is.
        ("UPDATE users SET password_hash = 'x'", "permission denied"),
        ("UPDATE users SET role = 'staff'", "permission denied"),
        ("UPDATE sessions SET user_id = 'd03-rui'", "permission denied"),
        ("UPDATE sessions SET expires_at = now() + interval '1 year'", "permission denied"),
        ("DELETE FROM sessions", "permission denied"),
        # Notices to the agent: delivery is marked, but a notice cannot be removed or changed in what it says.
        ("DELETE FROM agent_notices", "permission denied"),
        ("UPDATE agent_notices SET decision = 'approved'", "permission denied"),
        ("UPDATE agent_notices SET proposal_id = 'd03-r1'", "permission denied"),
        # What the live model cost: added and read, never lowered or removed, so a restart cannot reset it.
        ("DELETE FROM model_spend", "permission denied"),
        ("UPDATE model_spend SET usd = 0", "permission denied"),
        ("INSERT INTO model_spend (id, at, role, usd, uncertain) VALUES ('x', now(), 'agent', -1, false)", "usd"),
        # In-flight budget reservations: added and settled once, never deleted or altered in amount/expiry.
        ("DELETE FROM model_spend_reservations", "permission denied"),
        ("UPDATE model_spend_reservations SET worst_case_usd = 0", "permission denied"),
        ("UPDATE model_spend_reservations SET expires_at = now()", "permission denied"),
        (
            "INSERT INTO model_spend_reservations (id, created_at, expires_at, worst_case_usd) "
            "VALUES ('r1', now(), now() + interval '1 minute', -0.01)",
            "worst_case_usd",
        ),
        (
            "INSERT INTO model_spend_reservations (id, created_at, expires_at, worst_case_usd) "
            "VALUES ('r2', now(), now(), 0.1)",
            "expires_at",
        ),
        # Rate limits: hits can increment and expired windows prune, but bucket/key/window identity cannot be rewritten.
        ("UPDATE rate_limits SET bucket = 'other'", "permission denied"),
        ("UPDATE rate_limits SET key = 'other'", "permission denied"),
        ("UPDATE rate_limits SET window_start = 0", "permission denied"),
        # Two-phase payment outbox & webhook log: committed financial fields & webhook history stay locked.
        ("UPDATE refund_operations SET idempotency_key = 'x'", "permission denied"),
        ("UPDATE refund_operations SET payment_id = 'x'", "permission denied"),
        ("DELETE FROM refund_operations", "permission denied"),
        ("DELETE FROM payment_outbox", "permission denied"),
        ("UPDATE payment_outbox SET amount_minor = 1", "permission denied"),
        ("UPDATE payment_outbox SET idempotency_key = 'x'", "permission denied"),
        ("UPDATE payment_outbox SET payment_id = 'x'", "permission denied"),
        ("DELETE FROM payment_webhook_events", "permission denied"),
        ("UPDATE payment_webhook_events SET outcome = 'applied'", "permission denied"),
        # A rejection carries its reason for the customer and an approval none; neither changes afterwards.
        (
            "INSERT INTO staff_decisions (id, proposal_id, staff_id, decision, content_hash, decided_at) "
            "VALUES ('x', 'd03-r1', 'd03-rui', 'rejected', 'h', now())",
            "staff_decisions_reason",
        ),
        (
            "INSERT INTO staff_decisions (id, proposal_id, staff_id, decision, content_hash, decided_at, reason) "
            "VALUES ('x', 'd03-r1', 'd03-rui', 'rejected', 'h', now(), ' ')",
            "staff_decisions_reason",
        ),
        (
            "INSERT INTO staff_decisions (id, proposal_id, staff_id, decision, content_hash, decided_at, reason) "
            "VALUES ('x', 'd03-r1', 'd03-rui', 'approved', 'h', now(), 'Fine.')",
            "staff_decisions_reason",
        ),
        ("UPDATE staff_decisions SET reason = 'Changed.'", "permission denied"),
    ],
)
def test_application_role_is_refused(db, statement, error):
    seed(db("owner"), DEVELOPMENT["D03"], POLICY)
    with pytest.raises(DBAPIError, match=error), db("app").begin() as conn:
        conn.execute(text(statement))
