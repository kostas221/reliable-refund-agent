"""Two-phase asynchronous payment reconciliation on real PostgreSQL 18 (migration 0012).

Proves:
1. Transactional outbox commits and rolls back atomically with refund_operations and ledger_lines.
2. Full 2-phase flow: execute -> SKIP LOCKED dispatch -> HMAC-SHA256 signed webhook -> settled + idempotent replay.
3. Crash right after gateway accepts refund recovers after lease expiry using the exact same Idempotency-Key (1 payout).
4. Concurrent outbox workers claim each pending payout at most once via FOR UPDATE SKIP LOCKED.
5. Early-arriving webhooks bind external_refund_id cleanly, and terminal 'succeeded' is monotonic.
6. Transient outages retry cleanly; permanent 4xx gateway failures mark failed and audit.
7. Webhook HTTP door rejects invalid signatures, stale timestamps, oversized bodies, and rate-limit floods.
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from refund_agent import payments, refunds
from refund_agent.api.app import create_app
from refund_agent.api.rate_limit import RateLimits
from refund_agent.fixtures import seed
from refund_agent.payments import (
    SIGNATURE_HEADER,
    SimulatedPaymentGateway,
    dispatch_outbox,
    sign_webhook_payload,
)
from refund_agent.refunds import Actor, confirm, decide, execute, open_conversation, propose
from tests.acceptance.flows import DEVELOPMENT, POLICY, rows
from tests.acceptance.test_http import Clock

D01 = DEVELOPMENT["D01"]
NOW = D01.now
CUSTOMER = Actor("customer", "d01-ana")
AGENT = Actor("agent", "d01-ana")
STAFF = Actor("staff", "d01-rui")
WEBHOOK_SECRET = "whsec_test_reconciliation_secret"


def _approve_mug(db):
    seed(db("owner"), D01, POLICY)
    app = db("app")
    conv = open_conversation(app, CUSTOMER, NOW)
    prop = propose(app, AGENT, conv, "d01-o1", ["d01-o1-u1"], "propose-1", NOW, POLICY)
    confirm(app, CUSTOMER, prop.id, "confirmed", NOW, POLICY)
    assert decide(app, STAFF, prop.id, "approved", NOW, POLICY) == "approved"
    return app, conv, prop.id


def _post_signed_webhook(client: TestClient, event: dict, *, secret: str = WEBHOOK_SECRET, ts: int) -> object:
    raw = json.dumps(event, separators=(",", ":")).encode()
    sig = sign_webhook_payload(raw, secret, ts)
    return client.post("/api/webhooks/payments", content=raw, headers={SIGNATURE_HEADER: sig})


def test_execute_writes_transactional_outbox_atomically_and_rolls_back_on_ledger_crash(db, monkeypatch):
    app, conv, prop_id = _approve_mug(db)

    def crash_on_ledger(point: str, key: str) -> None:
        if point == "ledger":
            raise RuntimeError("power lost before ledger lines")

    monkeypatch.setattr(refunds, "failpoint", crash_on_ledger)
    with pytest.raises(RuntimeError, match="power lost"):
        execute(app, AGENT, prop_id, "exec-1", NOW, POLICY, conversation_id=conv)

    # Atomic rollback: neither refund_operations nor payment_outbox exists.
    assert rows(app, "SELECT count(*) FROM refund_operations") == [(0,)]
    assert rows(app, "SELECT count(*) FROM payment_outbox") == [(0,)]

    monkeypatch.setattr(refunds, "failpoint", lambda point, key: None)
    receipt = execute(app, AGENT, prop_id, "exec-1", NOW, POLICY, conversation_id=conv)
    op_id = receipt["operation_id"]

    assert rows(app, "SELECT id, external_status, external_refund_id, settled_at FROM refund_operations") == [
        (op_id, "pending", None, None)
    ]
    assert rows(
        app,
        "SELECT operation_id, idempotency_key, amount_minor, currency, status FROM payment_outbox",
    ) == [(op_id, f"payout-{op_id}", 4990, "BRL", "pending")]


def test_full_two_phase_flow_dispatch_and_signed_webhook_settlement(db):
    app_engine, conv, prop_id = _approve_mug(db)
    business = Clock(NOW)
    wall = Clock(datetime(2027, 1, 2, 12, 0, 0, tzinfo=UTC))
    receipt = execute(app_engine, AGENT, prop_id, "exec-1", business(), POLICY, conversation_id=conv)
    op_id = receipt["operation_id"]

    gw = SimulatedPaymentGateway(async_settlement=True)
    assert dispatch_outbox(app_engine, gw, business, worker_id="outbox-1") == 1
    assert (gw.total_calls, gw.unique_payouts) == (1, 1)

    ext_id = rows(app_engine, "SELECT external_refund_id FROM refund_operations")[0][0]
    assert ext_id.startswith("sim_re_")
    assert rows(app_engine, "SELECT external_status, settled_at FROM refund_operations") == [("submitted", None)]
    assert rows(app_engine, "SELECT status, attempts FROM payment_outbox") == [("submitted", 1)]

    # Signed webhook settles the submitted refund to terminal 'succeeded'.
    api = create_app(
        app_engine,
        POLICY,
        business,
        wall_clock=wall,
        payment_gateway=gw,
        payment_webhook_secret=WEBHOOK_SECRET,
    )
    client = TestClient(api, base_url="https://testserver")
    business.at += timedelta(seconds=10)
    event = {
        "id": "evt_settle_001",
        "provider": "simulated",
        "type": "refund.succeeded",
        "data": {"external_refund_id": ext_id},
    }
    resp = _post_signed_webhook(client, event, ts=int(wall().timestamp()))
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "applied",
        "event_id": "evt_settle_001",
        "operation_id": op_id,
        "external_status": "succeeded",
        "external_refund_id": ext_id,
    }
    assert rows(app_engine, "SELECT external_status, settled_at IS NOT NULL FROM refund_operations") == [
        ("succeeded", True)
    ]
    assert rows(app_engine, "SELECT status, settled_at IS NOT NULL FROM payment_outbox") == [("succeeded", True)]

    # Replaying the exact same signed webhook is a 200 duplicate no-op with zero extra audit rows.
    audit_before = rows(app_engine, "SELECT count(*) FROM audit_events")[0][0]
    replay = _post_signed_webhook(client, event, ts=int(wall().timestamp()))
    assert replay.status_code == 200
    assert replay.json()["status"] == "duplicate"
    assert rows(app_engine, "SELECT count(*) FROM audit_events")[0][0] == audit_before


def test_crash_after_gateway_accepts_recovers_via_lease_expiry_with_same_idempotency_key(db, monkeypatch):
    app_engine, conv, prop_id = _approve_mug(db)
    clock = Clock(NOW)
    receipt = execute(app_engine, AGENT, prop_id, "exec-1", clock(), POLICY, conversation_id=conv)
    op_id = receipt["operation_id"]

    gw = SimulatedPaymentGateway(async_settlement=True)

    def die_after_gateway(point: str, key: str) -> None:
        if point == "after_gateway":
            raise RuntimeError("SIGKILL right after Stripe returned 200")

    monkeypatch.setattr(payments, "failpoint", die_after_gateway)
    with pytest.raises(RuntimeError, match="SIGKILL"):
        dispatch_outbox(app_engine, gw, clock, lease_seconds=60.0, worker_id="worker-dead")

    # Gateway already accepted payout once, while PostgreSQL still shows status='pending' with active lease.
    assert (gw.total_calls, gw.unique_payouts) == (1, 1)
    assert rows(app_engine, "SELECT status, claimed_by FROM payment_outbox") == [("pending", "worker-dead")]

    monkeypatch.setattr(payments, "failpoint", lambda point, key: None)

    # Before lease expiry, another worker respects the active lease.
    clock.at += timedelta(seconds=30)
    assert dispatch_outbox(app_engine, gw, clock, lease_seconds=60.0, worker_id="worker-alive") == 0

    # After lease expiry, worker-alive retries with the EXACT SAME Idempotency-Key -> zero duplicate payout!
    clock.at += timedelta(seconds=31)
    assert dispatch_outbox(app_engine, gw, clock, lease_seconds=60.0, worker_id="worker-alive") == 1
    assert (gw.total_calls, gw.unique_payouts) == (2, 1)
    assert gw.calls[0]["idempotency_key"] == gw.calls[1]["idempotency_key"] == f"payout-{op_id}"
    assert rows(app_engine, "SELECT external_status FROM refund_operations") == [("submitted",)]
    assert rows(app_engine, "SELECT status, claimed_until, claimed_by FROM payment_outbox") == [
        ("submitted", None, None)
    ]


def test_concurrent_outbox_workers_dispatch_each_refund_once_via_skip_locked(db):
    app_engine, conv, prop_id = _approve_mug(db)
    execute(app_engine, AGENT, prop_id, "exec-1", NOW, POLICY, conversation_id=conv)

    class SlowGateway(SimulatedPaymentGateway):
        def create_refund(self, **kwargs):
            time.sleep(0.12)
            return super().create_refund(**kwargs)

    gw = SlowGateway(async_settlement=False)
    engines = [db("app") for _ in range(4)]
    barrier = threading.Barrier(4, timeout=10)

    def run(idx: int) -> int:
        barrier.wait()
        return dispatch_outbox(engines[idx], gw, lambda: NOW, worker_id=f"worker-{idx}")

    with ThreadPoolExecutor(4) as pool:
        counts = sorted(f.result(timeout=15) for f in [pool.submit(run, i) for i in range(4)])

    assert counts == [0, 0, 0, 1]
    assert (gw.total_calls, gw.unique_payouts) == (1, 1)
    assert rows(app_engine, "SELECT external_status FROM refund_operations") == [("succeeded",)]


def test_early_webhook_before_dispatch_commit_and_terminal_monotonicity(db):
    app_engine, conv, prop_id = _approve_mug(db)
    business = Clock(NOW)
    wall = Clock(datetime(2027, 1, 2, 12, 0, 0, tzinfo=UTC))
    receipt = execute(app_engine, AGENT, prop_id, "exec-1", business(), POLICY, conversation_id=conv)
    op_id = receipt["operation_id"]

    api = create_app(app_engine, POLICY, business, wall_clock=wall, payment_webhook_secret=WEBHOOK_SECRET)
    client = TestClient(api, base_url="https://testserver")

    # Classic Stripe race: webhook arrives BEFORE dispatch_outbox commits external_refund_id!
    early = {
        "id": "evt_early_001",
        "provider": "stripe",
        "type": "refund.succeeded",
        "data": {"id": "re_stripe_early_42", "metadata": {"operation_id": op_id}},
    }
    resp = _post_signed_webhook(client, early, ts=int(wall().timestamp()))
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"
    assert rows(app_engine, "SELECT external_status, external_refund_id FROM refund_operations") == [
        ("succeeded", "re_stripe_early_42")
    ]
    assert rows(app_engine, "SELECT status, external_refund_id FROM payment_outbox") == [
        ("succeeded", "re_stripe_early_42")
    ]

    # Out-of-order late failure webhook CANNOT downgrade terminal 'succeeded'.
    stale_fail = {
        "id": "evt_late_fail_002",
        "provider": "stripe",
        "type": "refund.failed",
        "data": {"external_refund_id": "re_stripe_early_42", "failure_reason": "stale_event"},
    }
    downgrade = _post_signed_webhook(client, stale_fail, ts=int(wall().timestamp()))
    assert downgrade.status_code == 200
    assert downgrade.json()["status"] == "ignored_terminal"
    assert rows(app_engine, "SELECT external_status, external_error FROM refund_operations") == [("succeeded", None)]
    assert rows(app_engine, "SELECT event_id, outcome FROM payment_webhook_events ORDER BY event_id") == [
        ("evt_early_001", "applied"),
        ("evt_late_fail_002", "ignored_terminal"),
    ]


def test_transient_outage_retries_on_next_dispatch(db):
    app_engine, conv, prop_id = _approve_mug(db)
    execute(app_engine, AGENT, prop_id, "exec-1", NOW, POLICY, conversation_id=conv)

    flaky = SimulatedPaymentGateway(async_settlement=True, fail_next_transient=1)
    assert dispatch_outbox(app_engine, flaky, lambda: NOW) == 0
    assert rows(app_engine, "SELECT status, attempts, last_error IS NOT NULL FROM payment_outbox") == [
        ("pending", 1, True)
    ]
    assert dispatch_outbox(app_engine, flaky, lambda: NOW) == 1
    assert rows(app_engine, "SELECT status, attempts, last_error FROM payment_outbox") == [("submitted", 2, None)]


def test_permanent_gateway_error_marks_failed_and_audits(db):
    app_engine, conv, prop_id = _approve_mug(db)
    execute(app_engine, AGENT, prop_id, "exec-perm", NOW, POLICY, conversation_id=conv)

    declining = SimulatedPaymentGateway(permanent_failure="charge_already_refunded")
    assert dispatch_outbox(app_engine, declining, lambda: NOW) == 0
    assert rows(app_engine, "SELECT external_status, external_error FROM refund_operations") == [
        ("failed", "charge_already_refunded")
    ]
    assert rows(app_engine, "SELECT status, last_error FROM payment_outbox") == [("failed", "charge_already_refunded")]
    assert rows(app_engine, "SELECT event, outcome, reason FROM audit_events WHERE event = 'payment_dispatch'") == [
        ("payment_dispatch", "rejected", "gateway_permanent_error")
    ]


def test_webhook_security_rejects_bad_signature_expired_timestamp_oversized_and_rate_limit(db):
    seed(db("owner"), D01, POLICY)
    engine = db("app")
    wall = Clock(datetime(2027, 1, 2, 12, 0, 0, tzinfo=UTC))
    limits = RateLimits(sign_in_per_ip=30, sign_in_per_email=10, chat_per_customer=20, webhook_per_ip=4, window_s=60)
    api = create_app(
        engine,
        POLICY,
        Clock(NOW),
        wall_clock=wall,
        rate_limits=limits,
        payment_webhook_secret=WEBHOOK_SECRET,
    )
    client = TestClient(api, base_url="https://testserver")
    body = b'{"id":"evt_x","type":"refund.succeeded","data":{"external_refund_id":"sim_re_missing"}}'

    # 1. Missing signature -> 401
    assert client.post("/api/webhooks/payments", content=body).status_code == 401
    # 2. Tampered signature -> 401
    bad_sig = sign_webhook_payload(body + b"tamper", WEBHOOK_SECRET, int(wall().timestamp()))
    assert client.post("/api/webhooks/payments", content=body, headers={SIGNATURE_HEADER: bad_sig}).status_code == 401
    # 3. Expired timestamp (> 300s) -> 401
    old_sig = sign_webhook_payload(body, WEBHOOK_SECRET, int(wall().timestamp()) - 305)
    assert client.post("/api/webhooks/payments", content=body, headers={SIGNATURE_HEADER: old_sig}).status_code == 401
    # 4. Oversized payload (> 64 KiB) -> 413
    assert client.post("/api/webhooks/payments", content=b"x" * 70_000).status_code == 413
    # 5. Hit #5 within 60s exceeds webhook_per_ip=4 -> 429 with Retry-After
    throttled = client.post("/api/webhooks/payments", content=body)
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) > 0
