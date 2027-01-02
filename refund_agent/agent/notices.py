"""What the agent is told when people act outside the chat (plan section 5), and how it is told. Text only: it grants
nothing, and execute_refund still checks the database.

The first pilot showed why the wording matters. A notice that said only "approved by a staff member" left the agent
unsure whether the customer had confirmed, and once it asked the customer to confirm again instead of paying (D09).
A staff member decides only on a request the customer has confirmed, so the notice says both. A rejection's notice
also gives the staff member's reason, so the agent can pass it on (dialogue audit of 2026-10-18: without it the
customer learned only that the request was rejected).

A staff decision stores its notice in the same transaction (table agent_notices), and deliver_pending() hands the
stored notices to the agent. The customer's cancel and decline buttons store one too: in D28 (review of the model
comparison, 2026-10-24) the customer cancelled before the staff decision and the agent, told nothing, asked the
customer to cancel with the button; in the final evaluation of v1.1 (2026-10-26) the agent said seven times that a
declined request still waited for the customer's button. A button's notice starts no run: the agent reads it at the
customer's next message, since a run with no customer message in front of it was filled with a new proposal
(confirmation run of 2026-10-24). The server calls deliver_pending() after a decision or a button, when it starts and
every few seconds, so a server that stops between the decision and the agent's run loses nothing (outside review of
2026-10-15). The evaluation runner calls it too, so it measures the product's path.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from sqlalchemy import Engine, text

from refund_agent.agent.costs import BudgetExceeded

if TYPE_CHECKING:
    from refund_agent.agent.graph import Agent

MAX_ATTEMPTS = 3  # a delivery that keeps failing stops here, so a failing model is not called without end
DEFAULT_LEASE_SECONDS = 120.0  # long enough for a slow model call, short enough to recover after a hard crash

log = logging.getLogger("refund_agent.notices")


def staff_decision(proposal_id: str, decision: Literal["approved", "rejected"], reason: str | None = None) -> str:
    if decision == "approved":
        return (
            f"The customer confirmed request {proposal_id} and a staff member approved it, so it is ready to be paid."
        )
    rejected = f"The customer confirmed request {proposal_id}, but a staff member rejected it, so nothing will be paid."
    return f'{rejected} The staff member gave this reason for the customer: "{reason}"' if reason else rejected


def customer_cancelled(proposal_id: str, status: str) -> str:
    """The customer pressed cancel; a request that had already expired or stopped being valid was closed as such."""
    if status == "cancelled":
        return f"The customer cancelled request {proposal_id} with the button on its card, so nothing will be paid."
    return f"The customer pressed cancel on request {proposal_id}, which was already {status}, so nothing will be paid."


def customer_declined(proposal_id: str, status: str) -> str:
    """The customer pressed decline on the proposal card; one already expired or no longer valid was closed as such."""
    if status == "cancelled":
        return f"The customer declined request {proposal_id} with the button on its card, so nothing will be paid."
    return (
        f"The customer pressed decline on request {proposal_id}, which was already {status}, so nothing will be paid."
    )


# The customer's buttons, told to the agent at the customer's next message; a staff decision wakes it.
CUSTOMER_BUTTONS = {"cancelled": customer_cancelled, "declined": customer_declined}


def notice_text(proposal_id: str, decision: str, reason: str | None, status: str) -> str:
    if decision in CUSTOMER_BUTTONS:
        return CUSTOMER_BUTTONS[decision](proposal_id, status)
    return staff_decision(proposal_id, decision, reason)


def _claim_next(
    engine: Engine,
    *,
    now: datetime,
    claim_until: datetime,
    worker: str,
    conversation_id: str | None,
    skip_ids: set[str],
) -> dict | None:
    """Atomically lease the oldest claimable notice using FOR UPDATE SKIP LOCKED."""
    params: dict[str, object] = {
        "most": MAX_ATTEMPTS,
        "now": now,
        "claim_until": claim_until,
        "worker": worker,
        "conversation": conversation_id,
    }
    skip_clause = ""
    if skip_ids:
        skip_clause = "AND NOT (id = ANY(CAST(:skip_ids AS text[]))) "
        params["skip_ids"] = sorted(skip_ids)
    sql = (
        "WITH candidate AS ("
        "    SELECT id FROM agent_notices "
        "    WHERE delivered_at IS NULL AND attempts < :most "
        "    AND (claimed_until IS NULL OR claimed_until <= :now) "
        "    AND (CAST(:conversation AS text) IS NULL OR conversation_id = :conversation) "
        f"    {skip_clause}"
        "    ORDER BY created_at, id "
        "    FOR UPDATE SKIP LOCKED "
        "    LIMIT 1"
        "), claimed AS ("
        "    UPDATE agent_notices n "
        "    SET claimed_until = :claim_until, claimed_by = :worker "
        "    FROM candidate c "
        "    WHERE n.id = c.id "
        "    RETURNING n.id, n.conversation_id, n.proposal_id, n.decision"
        ") "
        "SELECT c.id, c.conversation_id, c.proposal_id, c.decision, d.reason, p.status "
        "FROM claimed c "
        "JOIN proposals p ON p.id = c.proposal_id "
        "LEFT JOIN staff_decisions d ON d.proposal_id = c.proposal_id"
    )
    with engine.begin() as conn:
        row = conn.execute(text(sql), params).mappings().first()
    return None if row is None else dict(row)


def deliver_pending(
    engine: Engine,
    agent: Agent,
    clock: Callable[[], datetime],
    conversation_id: str | None = None,
    *,
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    worker_id: str | None = None,
) -> int:
    """Tell the agent of the staff decisions it has not been told of yet, oldest first, in every conversation or in
    one. Returns how many were delivered.

    Each pending notice is atomically leased via `FOR UPDATE SKIP LOCKED` before calling the agent, so concurrent
    workers never race to issue duplicate LLM calls for the same approval. A notice is marked delivered only after
    the agent's run, and the agent ignores a notice ID it has already applied, so lease expiry after a hard crash
    recovers cleanly without duplicate refunds.
    """
    worker = worker_id or f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tried: set[str] = set()
    delivered = 0
    while True:
        now = clock()
        notice = _claim_next(
            engine,
            now=now,
            claim_until=now + timedelta(seconds=lease_seconds),
            worker=worker,
            conversation_id=conversation_id,
            skip_ids=tried,
        )
        if notice is None:
            break
        tried.add(notice["id"])
        try:
            event = notice_text(notice["proposal_id"], notice["decision"], notice["reason"], notice["status"])
            # A staff decision wakes the agent, which pays an approved request or passes on a rejection's reason; the
            # customer's buttons are read at the customer's next message (confirmation run of 2026-10-24).
            wake = notice["decision"] not in CUSTOMER_BUTTONS
            agent.notify(notice["conversation_id"], event, notice_id=notice["id"], wake=wake)
        except BudgetExceeded:
            _mark(engine, notice["id"], "claimed_until = NULL, claimed_by = NULL")
            raise  # a paid run's stop, not a failed delivery: the notice stays pending and the run ends
        except Exception as error:  # the decision stays stored; the notice is tried again later
            log.warning("notice %s not delivered: %s", notice["id"], error)
            _mark(
                engine,
                notice["id"],
                "attempts = attempts + 1, last_error = :error, claimed_until = NULL, claimed_by = NULL",
                error=str(error)[:500],
            )
            continue
        _mark(
            engine,
            notice["id"],
            "attempts = attempts + 1, delivered_at = :now, last_error = NULL, claimed_until = NULL, claimed_by = NULL",
            now=clock(),
        )
        delivered += 1
    return delivered


def _mark(engine: Engine, notice_id: str, assignments: str, **values: object) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(f"UPDATE agent_notices SET {assignments} WHERE id = :id AND delivered_at IS NULL"),
            {"id": notice_id, **values},
        )
