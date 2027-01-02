"""Multi-instance production hardening on real PostgreSQL 18 (migration 0011).

Verifies four properties that previously relied on single-process RAM state:
1. Per-conversation turn locking via PostgreSQL advisory locks across independent Agent instances.
2. Atomic notice leasing via FOR UPDATE SKIP LOCKED across concurrent workers, plus crash lease expiry.
3. Shared atomic USD budget reservations across independent DatabaseBudget instances, plus crash TTL expiry.
4. Atomic PostgreSQL fixed-window rate limiting on sign-in (IP + hashed email) and customer chat doors.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import text

from refund_agent import db as database
from refund_agent.agent.costs import BudgetExceeded
from refund_agent.agent.graph import Agent, AgentBusy
from refund_agent.agent.model import ScriptedModel
from refund_agent.agent.notices import deliver_pending
from refund_agent.api import live
from refund_agent.api.app import create_app
from refund_agent.api.auth import set_password
from refund_agent.api.rate_limit import RateLimits
from refund_agent.fixtures import seed
from refund_agent.refunds import Actor, confirm, decide, open_conversation
from tests.acceptance.flows import DEVELOPMENT, POLICY, rows
from tests.acceptance.test_http import PASSWORD, Browser, Clock
from tests.acceptance.test_scripted_agent import ANA_MUG

D01 = DEVELOPMENT["D01"]
NOW = D01.now
CUSTOMER = Actor("customer", "d01-ana")
STAFF = Actor("staff", "d01-rui")


def _new_agent(db, model, clock, *, lock_timeout_s: float = 60.0):
    engine = db("app")
    conn = database.checkpoint_connection("app", engine.url.database)
    agent = Agent(engine, POLICY, model, PostgresSaver(conn), clock, lock_timeout_s=lock_timeout_s)
    return engine, conn, agent


def test_two_agent_instances_serialize_turns_via_postgres_advisory_locks(db):
    seed(db("owner"), D01, POLICY)
    conversation = open_conversation(db("app"), CUSTOMER, NOW)
    _, conn_a, agent_a = _new_agent(db, ScriptedModel(ANA_MUG), lambda: NOW)
    _, conn_b, agent_b = _new_agent(db, ScriptedModel(ANA_MUG), lambda: NOW, lock_timeout_s=0.15)
    try:
        with agent_a._turn(conversation, wait=False):
            # A completely separate Agent instance (second process/pod) immediately sees the conversation is busy.
            with pytest.raises(AgentBusy):
                agent_b.receive(conversation, "Are you still there?")
            # wait=True respects lock_timeout_s and fails cleanly with AgentBusy instead of hanging forever.
            with pytest.raises(AgentBusy):
                agent_b.notify(conversation, "Late event.", wake=False)

        # Once worker A releases its advisory lock, a waiting worker B proceeds sequentially.
        _, conn_c, agent_c = _new_agent(db, ScriptedModel(ANA_MUG), lambda: NOW, lock_timeout_s=5.0)
        try:
            entered = threading.Event()
            release = threading.Event()
            finished_at: list[float] = []

            def holder() -> None:
                with agent_a._turn(conversation, wait=False):
                    entered.set()
                    release.wait(5)

            def waiter() -> None:
                entered.wait(5)
                agent_c.notify(conversation, "Sequential event.", notice_id="seq-1", wake=False)
                finished_at.append(time.monotonic())

            t_hold = threading.Thread(target=holder)
            t_wait = threading.Thread(target=waiter)
            t_hold.start()
            t_wait.start()
            assert entered.wait(5)
            time.sleep(0.15)
            released_at = time.monotonic()
            release.set()
            t_hold.join(timeout=5)
            t_wait.join(timeout=5)

            assert len(finished_at) == 1
            assert finished_at[0] >= released_at
            assert any(m.get("notice_id") == "seq-1" for m in agent_c.messages(conversation))
        finally:
            conn_c.close()
    finally:
        conn_a.close()
        conn_b.close()


def test_concurrent_workers_claim_approved_notice_once_via_skip_locked(db):
    seed(db("owner"), D01, POLICY)
    app_engine = db("app")
    conversation = open_conversation(app_engine, CUSTOMER, NOW)

    # First, create and approve a proposal so one pending notice exists in agent_notices.
    _, setup_conn, setup_agent = _new_agent(db, ScriptedModel(ANA_MUG), lambda: NOW)
    try:
        setup_agent.receive(conversation, "Please refund my blue mug.")
        proposal = rows(app_engine, "SELECT id FROM proposals")[0][0]
        confirm(app_engine, CUSTOMER, proposal, "confirmed", NOW, POLICY)
        assert decide(app_engine, STAFF, proposal, "approved", NOW, POLICY) == "approved"
    finally:
        setup_conn.close()

    # Now two independent workers race simultaneously to deliver pending notices.
    class SlowScripted(ScriptedModel):
        def respond(self, instructions, messages, tools):
            time.sleep(0.15)
            return super().respond(instructions, messages, tools)

    model_1, model_2 = SlowScripted(ANA_MUG), SlowScripted(ANA_MUG)
    eng_1, conn_1, agent_1 = _new_agent(db, model_1, lambda: NOW)
    eng_2, conn_2, agent_2 = _new_agent(db, model_2, lambda: NOW)
    barrier = threading.Barrier(2, timeout=10)
    try:

        def run_worker(engine, agent, worker_name):
            barrier.wait()
            return deliver_pending(engine, agent, lambda: NOW, worker_id=worker_name)

        with ThreadPoolExecutor(2) as pool:
            f1 = pool.submit(run_worker, eng_1, agent_1, "worker-1")
            f2 = pool.submit(run_worker, eng_2, agent_2, "worker-2")
            counts = sorted([f1.result(timeout=15), f2.result(timeout=15)])

        assert counts == [0, 1]
        # Exactly one worker called the model; the other skipped cleanly with zero LLM calls.
        assert sorted([len(model_1.requests), len(model_2.requests)]) == [0, 2]
        assert rows(app_engine, "SELECT count(*) FROM refund_operations") == [(1,)]
        assert rows(
            app_engine,
            "SELECT attempts, delivered_at IS NOT NULL, claimed_until, claimed_by FROM agent_notices",
        ) == [(1, True, None, None)]
    finally:
        conn_1.close()
        conn_2.close()


def test_crashed_worker_notice_lease_recovers_after_expiry(db):
    seed(db("owner"), D01, POLICY)
    app_engine = db("app")
    clock = Clock(NOW)
    conversation = open_conversation(app_engine, CUSTOMER, NOW)
    _, conn, agent = _new_agent(db, ScriptedModel(ANA_MUG), clock)
    try:
        agent.receive(conversation, "Please refund my blue mug.")
        proposal = rows(app_engine, "SELECT id FROM proposals")[0][0]
        confirm(app_engine, CUSTOMER, proposal, "confirmed", NOW, POLICY)
        assert decide(app_engine, STAFF, proposal, "approved", NOW, POLICY) == "approved"

        # Simulate worker-crashed holding an active 120s lease that never finished.
        with app_engine.begin() as c:
            c.execute(
                text("UPDATE agent_notices SET claimed_until = :until, claimed_by = 'worker-dead'"),
                {"until": NOW + timedelta(seconds=120)},
            )

        # Before lease expiry, worker-2 does not steal the in-flight notice.
        clock.at = NOW + timedelta(seconds=60)
        assert deliver_pending(app_engine, agent, clock, worker_id="worker-2") == 0
        assert rows(app_engine, "SELECT count(*) FROM refund_operations") == [(0,)]

        # Once the lease expires, worker-2 reclaims and completes delivery cleanly.
        clock.at = NOW + timedelta(seconds=121)
        assert deliver_pending(app_engine, agent, clock, worker_id="worker-2") == 1
        assert rows(app_engine, "SELECT count(*) FROM refund_operations") == [(1,)]
    finally:
        conn.close()


def test_two_database_budget_instances_enforce_one_shared_cap_under_race(db):
    clock = Clock(datetime(2027, 1, 2, 12, 0, tzinfo=UTC))
    workers = [live.session_budget(db("app"), 1.0, wall_clock=clock) for _ in range(8)]
    barrier = threading.Barrier(len(workers), timeout=10)
    winners: list[int] = []
    lock = threading.Lock()

    def compete(idx: int) -> None:
        barrier.wait()
        try:
            workers[idx].reserve(0.6)
            with lock:
                winners.append(idx)
        except BudgetExceeded:
            pass

    with ThreadPoolExecutor(len(workers)) as pool:
        futures = [pool.submit(compete, i) for i in range(len(workers))]
        for f in futures:
            f.result(timeout=15)

    assert len(winners) == 1
    winner = workers[winners[0]]
    observer = workers[(winners[0] + 1) % len(workers)]

    # Another instance immediately sees the in-flight reservation in PostgreSQL.
    assert observer.held_usd == pytest.approx(0.6)
    assert observer.spent_usd == pytest.approx(0.0)
    assert observer.left_usd == pytest.approx(0.4)

    # Settling atomically releases the reservation and writes actual spend in one transaction.
    winner.settle("agent", 0.15, reserved=0.6)
    assert observer.held_usd == pytest.approx(0.0)
    assert observer.spent_usd == pytest.approx(0.15)
    assert observer.left_usd == pytest.approx(0.85)

    # Now a second instance can reserve against the remaining $0.85.
    observer.reserve(0.6)
    assert winner.held_usd == pytest.approx(0.6)
    assert winner.left_usd == pytest.approx(0.25)


def test_abandoned_budget_reservation_expires_after_ttl(db):
    clock = Clock(datetime(2027, 1, 2, 12, 0, tzinfo=UTC))
    crashed = live.session_budget(db("app"), 1.0, wall_clock=clock, reservation_ttl_s=60.0)
    peer = live.session_budget(db("app"), 1.0, wall_clock=clock, reservation_ttl_s=60.0)

    crashed.reserve(0.8)  # process dies before calling settle()
    clock.at += timedelta(seconds=30)
    with pytest.raises(BudgetExceeded, match=r"\$0\.8000 held by requests in flight"):
        peer.reserve(0.5)

    clock.at += timedelta(seconds=31)  # past the 60s TTL
    assert peer.held_usd == pytest.approx(0.0)
    peer.reserve(0.5)
    assert peer.held_usd == pytest.approx(0.5)


def test_sign_in_rate_limits_by_ip_and_by_email_and_resets_after_window(db):
    seed(db("owner"), D01, POLICY)
    for person in (*D01.fixture.customers, *D01.fixture.staff):
        set_password(db("owner"), person.id, PASSWORD)
    engine = db("app")
    wall = Clock(datetime(2027, 1, 2, 12, 0, 10, tzinfo=UTC))
    limits = RateLimits(sign_in_per_ip=4, sign_in_per_email=2, chat_per_customer=5, window_s=60)
    app = create_app(engine, POLICY, Clock(NOW), wall_clock=wall, rate_limits=limits)
    browser = Browser(app)

    # 2 wrong attempts hit email cap of 2; 3rd attempt on same email gets 429 even with the right password.
    assert browser.sign_in("ana.lima@example.test", "wrong-1").status_code == 401
    assert browser.sign_in("ana.lima@example.test", "wrong-2").status_code == 401
    blocked = browser.sign_in("ana.lima@example.test", PASSWORD)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0

    # Plaintext email addresses are never stored in rate_limits.
    stored_keys = [row[0] for row in rows(engine, "SELECT key FROM rate_limits WHERE bucket = 'sign_in_email'")]
    assert stored_keys and all("@" not in key for key in stored_keys)

    # Another email from the same IP still succeeds for hit #4 of sign_in_ip, then #5 hits the IP ceiling.
    assert browser.sign_in("rui.costa@shop.example.test", PASSWORD).status_code == 200
    ip_blocked = browser.sign_in("rui.costa@shop.example.test", PASSWORD)
    assert ip_blocked.status_code == 429

    # Advancing past the 60s fixed window resets counters and prunes old windows.
    wall.at += timedelta(seconds=61)
    assert browser.sign_in("ana.lima@example.test", PASSWORD).status_code == 200


def test_chat_rate_limit_blocks_denial_of_wallet_before_calling_model(db):
    scenario = DEVELOPMENT["D07"]
    owner = db("owner")
    seed(owner, scenario, POLICY)
    for person in (*scenario.fixture.customers, *scenario.fixture.staff):
        set_password(owner, person.id, PASSWORD)
    engine = db("app")
    wall = Clock(datetime(2027, 1, 2, 12, 0, 5, tzinfo=UTC))

    class EchoModel:
        name = "echo"

        def __init__(self):
            self.calls = 0

        def respond(self, instructions, messages, tools):
            from refund_agent.agent.model import ModelTurn

            self.calls += 1
            return ModelTurn(text=f"Reply {self.calls}")

    echo = EchoModel()
    conn = database.checkpoint_connection("app", engine.url.database)
    try:
        agent = Agent(engine, POLICY, echo, PostgresSaver(conn), Clock(scenario.now))
        limits = RateLimits(sign_in_per_ip=30, sign_in_per_email=10, chat_per_customer=2, window_s=60)
        app = create_app(engine, POLICY, Clock(scenario.now), wall_clock=wall, agent=agent, rate_limits=limits)

        emails = {c.id: c.email for c in scenario.fixture.customers}
        gabi = Browser(app)
        hugo = Browser(app)
        assert gabi.sign_in(emails["d07-gabi"], PASSWORD).status_code == 200
        assert hugo.sign_in(emails["d07-hugo"], PASSWORD).status_code == 200

        gabi_conv = gabi.post("/api/conversations").json()["conversation_id"]
        hugo_conv = hugo.post("/api/conversations").json()["conversation_id"]

        assert gabi.post(f"/api/conversations/{gabi_conv}/messages", {"text": "First"}).status_code == 200
        assert gabi.post(f"/api/conversations/{gabi_conv}/messages", {"text": "Second"}).status_code == 200
        assert echo.calls == 2

        # 3rd message from Gabi within 60s is rejected with 429 BEFORE touching the model.
        throttled = gabi.post(f"/api/conversations/{gabi_conv}/messages", {"text": "Spam"}).status_code
        assert throttled == 429
        assert echo.calls == 2

        # Another customer (Hugo) has an independent bucket and is not throttled by Gabi.
        assert hugo.post(f"/api/conversations/{hugo_conv}/messages", {"text": "Hi"}).status_code == 200
        assert echo.calls == 3

        # Next fixed window restores Gabi's access.
        wall.at += timedelta(seconds=61)
        assert gabi.post(f"/api/conversations/{gabi_conv}/messages", {"text": "After wait"}).status_code == 200
        assert echo.calls == 4
    finally:
        conn.close()
