"""The HTTP layer: the doors of the customer screen and the staff console (plan sections 5, 7 and 8).

Who acts comes from the session and from the door: the customer's doors act as Actor("customer", user), the
console's as Actor("staff", user), and a signed-in user of the other role is refused at the door. Request bodies carry
only the sign-in fields or a decision; any other field, such as an amount, an actor or a configuration, makes the
request invalid. Every change needs the session's CSRF token in the X-CSRF-Token header.

There is no door that proposes or executes a refund: those are tools of the agent, which runs inside the backend in
the customer's session. The chat door only hands the customer's text to the agent, and a staff decision wakes the
agent with a notice, after the answer is sent. The agent is built once when the server starts, and create_app refuses
one in any configuration but A, so configuration C cannot be chosen or reached over HTTP.

A refusal by a domain service becomes an HTTP error that names the check. Anything that belongs to another customer
is "not found", so its existence is not revealed.

The mode door says, to anyone at the screen, whether the agent is the script of mock mode or a live model, that
payments are simulated, and, in live mode, the session's budget and whether the agent is paused (refund_agent/api/
live.py): a call stopped by the budget or the provider's credit is answered 503 agent_paused, and the customer's
message stays stored.
"""

# No `from __future__ import annotations` here: FastAPI reads the parameter types of the routes, and the session
# dependencies are defined inside create_app, where string annotations could not be resolved.
import json
import logging
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, text

from refund_agent import payments, reads
from refund_agent.agent import notices
from refund_agent.agent.costs import Budget, BudgetExceeded
from refund_agent.agent.graph import Agent, AgentBusy, AgentLoopError
from refund_agent.agent.model import ModelError
from refund_agent.api import auth, rate_limit
from refund_agent.policy import Policy
from refund_agent.refunds import Actor, Refused, cancel, confirm, decide, hand_off, open_conversation, take_handoff

Clock = Callable[[], datetime]

# A refused check becomes this status; any other check is a conflict with the current state (409).
STATUS_OF_CHECK = {"actor_owns": 404, "staff_role": 403, "valid_values": 422}
MAX_WEBHOOK_BYTES = 65_536


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SignInBody(_Body):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class ConfirmationBody(_Body):
    decision: Literal["confirmed", "declined"]


class MessageBody(_Body):
    text: str = Field(min_length=1, max_length=2000)


class DecisionBody(_Body):
    decision: Literal["approved", "rejected"]
    reason: str | None = Field(
        default=None, max_length=2000
    )  # a rejection's reason for the customer; checked by decide


def _real_time() -> datetime:
    return datetime.now(UTC)


def _not_found() -> HTTPException:
    return HTTPException(404, "not_found")


def with_screens(app: FastAPI, directory: Path) -> FastAPI:
    """Serves the built screens (`npm run build --prefix frontend`) from the API's own origin, as Vite's proxy does in
    development, so the session cookie stays on one origin. Mounted after every door, so each /api path keeps its own
    answer; the screens answer only paths the API does not hold."""
    app.mount("/", StaticFiles(directory=directory, html=True), name="screens")
    return app


def create_app(
    engine: Engine,
    policy: Policy,
    clock: Clock,
    *,
    wall_clock: Clock = _real_time,
    secure_cookies: bool = True,
    agent: Agent | None = None,
    deliver_every_s: float | None = None,
    budget: Budget | None = None,
    rate_limits: rate_limit.RateLimits | None = rate_limit.DEFAULT_RATE_LIMITS,
    payment_gateway: payments.PaymentGateway | None = None,
    payment_webhook_secret: str | None = None,
    webhook_tolerance_s: int = payments.DEFAULT_WEBHOOK_TOLERANCE_S,
) -> FastAPI:
    """engine: the refund_app role. clock: the business time given to the services. wall_clock: real time, for
    sessions. secure_cookies: False only for a local demo over plain HTTP. agent: the agent behind the chat door,
    always in configuration A; without one the chat door answers 503. deliver_every_s: when set, pending notices to
    the agent are delivered when the server starts and then this often, so a decision stored just before a stop is
    still delivered (tests leave it unset and deliver explicitly). budget: the live model's one budget, shown by the
    mode door; None in mock mode."""
    if agent is not None and agent.configuration != "A":
        raise ValueError("the lab configuration is never served over HTTP (plan section 10.5)")
    log = logging.getLogger("refund_agent.api")
    paused_logged: list[str] = []  # the latest pause written to the log, so a pause is logged once, not every round

    def deliver(conversation_id: str | None = None) -> None:
        """Hand the stored notices to the agent. The decisions are already stored, whatever happens here."""
        try:
            notices.deliver_pending(engine, agent, clock, conversation_id)
        except BudgetExceeded as stop:  # paused: the notice stays pending, uncounted, until the owner resumes
            if paused_logged[-1:] != [str(stop)]:
                log.warning("the agent is paused; staff decisions wait for it: %s", stop)
                paused_logged.append(str(stop))
        except Exception:
            log.exception("pending notices could not be delivered; they are tried again later")

    def dispatch_payments() -> None:
        """Send pending payment_outbox rows to the configured payment gateway."""
        if payment_gateway is None:
            return
        try:
            payments.dispatch_outbox(engine, payment_gateway, clock)
        except Exception:
            log.exception("pending payment outbox entries could not be dispatched; they are tried again later")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = threading.Event()
        if (agent is not None or payment_gateway is not None) and deliver_every_s:

            def loop() -> None:
                while True:
                    if agent is not None:
                        deliver()
                    if payment_gateway is not None:
                        dispatch_payments()
                    if stop.wait(deliver_every_s):
                        return

            threading.Thread(target=loop, name="agent-notices", daemon=True).start()
        yield
        stop.set()

    app = FastAPI(
        title="Reliable Refund Agent",
        version="1.5.0",
        summary="Customer screen and staff console. Refunds are proposed and executed only by the agent.",
        lifespan=lifespan,
    )

    @app.exception_handler(Refused)
    async def refused(request: Request, refusal: Refused) -> JSONResponse:
        status = STATUS_OF_CHECK.get(refusal.check, 409)
        if status == 404:
            return JSONResponse({"detail": "not_found"}, status_code=404)
        return JSONResponse({"detail": refusal.check, "explanation": refusal.detail}, status_code=status)

    def signed_in(request: Request) -> auth.SignedIn:
        token = request.cookies.get(auth.SESSION_COOKIE)
        user = auth.session_user(engine, token, wall_clock()) if token else None
        if user is None:
            raise HTTPException(401, "sign in first")
        return user

    def changing(request: Request, x_csrf_token: Annotated[str | None, Header()] = None) -> auth.SignedIn:
        user = signed_in(request)
        if not auth.csrf_matches(user, x_csrf_token):
            raise HTTPException(403, f"missing or wrong {auth.CSRF_HEADER} header")
        return user

    Reading = Annotated[auth.SignedIn, Depends(signed_in)]
    Changing = Annotated[auth.SignedIn, Depends(changing)]

    def customer(user: auth.SignedIn) -> Actor:
        if user.role != "customer":
            raise HTTPException(403, "this door is for customers")
        return Actor("customer", user.user_id)

    def staff(user: auth.SignedIn) -> Actor:
        if user.role != "staff":
            raise HTTPException(403, "this door is for staff")
        return Actor("staff", user.user_id)

    def me(user: auth.SignedIn) -> dict:
        return {
            "user_id": user.user_id,
            "role": user.role,
            "display_name": user.display_name,
            "csrf_token": user.csrf_token,
        }

    # Health and session

    @app.get("/api/health")
    def health() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/api/mode")
    def mode() -> dict:
        """What drives the agent and what a payment is, for the banner of every screen, signed in or not."""
        name = getattr(getattr(agent, "model", None), "name", None)
        kind = None if agent is None else ("scripted" if name == "scripted" else "model")
        with engine.connect() as conn:
            waiting = conn.execute(
                text(
                    "SELECT count(*) FROM agent_notices "
                    "WHERE delivered_at IS NULL AND decision IN ('approved', 'rejected')"
                )
            ).scalar_one()
        return {
            "agent": kind,
            "model": name if kind == "model" else None,
            "payments": payment_gateway.mode_name if payment_gateway is not None else "simulated",
            "budget": None
            if budget is None
            else {
                "limit_usd": round(budget.limit_usd, 4),
                "spent_usd": round(budget.spent_usd, 4),
                "left_usd": round(budget.left_usd, 4),
            },
            "paused": None if budget is None else budget.last_stop,
            "decisions_waiting": waiting,
        }

    @app.post("/api/session")
    def sign_in(body: SignInBody, request: Request, response: Response) -> dict:
        now = wall_clock()
        if rate_limits is not None:
            rate_limit.check(
                engine,
                bucket="sign_in_ip",
                key=rate_limit.client_ip(request),
                max_hits=rate_limits.sign_in_per_ip,
                window_s=rate_limits.window_s,
                now=now,
                detail="too many sign-in attempts; please wait and try again",
            )
            rate_limit.check(
                engine,
                bucket="sign_in_email",
                key=rate_limit.key_hash(body.email),
                max_hits=rate_limits.sign_in_per_email,
                window_s=rate_limits.window_s,
                now=now,
                detail="too many sign-in attempts; please wait and try again",
            )
        signed = auth.sign_in(engine, body.email, body.password, now)
        if signed is None:
            raise HTTPException(401, "wrong email or password")
        token, user = signed
        response.set_cookie(
            auth.SESSION_COOKIE,
            token,
            max_age=int(auth.SESSION_LIFETIME.total_seconds()),
            httponly=True,
            secure=secure_cookies,
            samesite="strict",
        )
        return me(user)

    @app.get("/api/session")
    def current_session(user: Reading) -> dict:
        return me(user)

    @app.delete("/api/session")
    def sign_out(request: Request, response: Response, user: Changing) -> dict:
        auth.sign_out(engine, request.cookies[auth.SESSION_COOKIE], wall_clock())
        response.delete_cookie(auth.SESSION_COOKIE, httponly=True, secure=secure_cookies, samesite="strict")
        return {"signed_out": True}

    @app.get("/api/policy")
    def policy_sections(user: Reading) -> dict:
        """The sections of the policy this server enforces: the ID a citation carries and the section's title, so the
        screens show a cited section by its title (docs/screens.md). The same for every signed-in person."""
        return {
            "version": policy.version,
            "sections": [{"citation": policy.citation(s.id), "title": s.title} for s in policy.sections],
        }

    # The customer's doors

    @app.get("/api/orders")
    def my_orders(user: Reading) -> list[dict]:
        actor = customer(user)
        with engine.connect() as conn:
            return reads.orders(conn, actor.user_id, policy.currency, clock())

    @app.get("/api/conversations")
    def my_conversations(user: Reading) -> list[dict]:
        actor = customer(user)
        with engine.connect() as conn:
            return reads.conversations(conn, actor.user_id)

    @app.post("/api/conversations", status_code=201)
    def start_conversation(user: Changing) -> dict:
        return {"conversation_id": open_conversation(engine, customer(user), clock())}

    @app.get("/api/conversations/{conversation_id}")
    def my_conversation(conversation_id: str, user: Reading) -> dict:
        actor = customer(user)
        with engine.connect() as conn:
            found = reads.conversation(conn, conversation_id, clock(), policy)
        if found is None or found["customer_id"] != actor.user_id:
            raise _not_found()
        return found

    def deliver_after(background: BackgroundTasks, proposal_id: str) -> None:
        """A button stored its notice, as a decision does: delivered after the answer is sent."""
        if agent is None:
            return
        with engine.connect() as conn:
            conversation = conn.execute(
                text("SELECT conversation_id FROM proposals WHERE id = :id"), {"id": proposal_id}
            ).scalar_one()
        background.add_task(deliver, conversation)

    @app.post("/api/proposals/{proposal_id}/confirmation")
    def confirm_proposal(proposal_id: str, body: ConfirmationBody, user: Changing, background: BackgroundTasks) -> dict:
        status = confirm(engine, customer(user), proposal_id, body.decision, clock(), policy)
        if body.decision == "declined":  # one refused on a card already closed waits for the periodic delivery
            deliver_after(background, proposal_id)
        return {"proposal_id": proposal_id, "status": status}

    @app.post("/api/proposals/{proposal_id}/cancellation")
    def cancel_proposal(proposal_id: str, user: Changing, background: BackgroundTasks) -> dict:
        status = cancel(engine, customer(user), proposal_id, clock(), policy)
        deliver_after(background, proposal_id)
        return {"proposal_id": proposal_id, "status": status}

    @app.post("/api/conversations/{conversation_id}/handoff", status_code=201)
    def ask_for_a_person(conversation_id: str, user: Changing) -> dict:
        reason = "the customer asked for a person"
        return {"handoff_id": hand_off(engine, customer(user), conversation_id, reason, clock())}

    @app.post("/api/conversations/{conversation_id}/messages")
    def talk_to_the_agent(conversation_id: str, body: MessageBody, user: Changing) -> dict:
        actor = customer(user)
        with engine.connect() as conn:
            owner = conn.execute(
                text("SELECT customer_id FROM conversations WHERE id = :id"), {"id": conversation_id}
            ).scalar()
        if owner != actor.user_id:
            raise _not_found()
        if agent is None:
            raise HTTPException(503, "the agent is not running")
        if rate_limits is not None:
            rate_limit.check(
                engine,
                bucket="chat_customer",
                key=actor.user_id,
                max_hits=rate_limits.chat_per_customer,
                window_s=rate_limits.window_s,
                now=wall_clock(),
                detail="too many messages; please wait a moment before sending another",
            )
        try:
            added = agent.receive(conversation_id, body.text)
        except AgentBusy as busy:
            raise HTTPException(409, "the agent is still answering the previous message") from busy
        except BudgetExceeded as stop:  # the message is stored; the agent answers it after the owner resumes
            log.warning("the agent is paused in %s: %s", conversation_id, stop)
            raise HTTPException(503, "agent_paused") from stop
        except (ModelError, AgentLoopError) as failure:
            log.warning("the agent could not answer in %s: %s", conversation_id, failure)
            raise HTTPException(503, "the agent could not answer; please try again") from failure
        return {"answers": [m["text"] for m in added if m["role"] == "agent" and m.get("text")]}

    # The staff console's doors

    @app.get("/api/staff/queue")
    def queue(user: Reading) -> dict:
        staff(user)
        with engine.connect() as conn:
            return reads.staff_queue(conn, clock(), policy)

    @app.get("/api/staff/proposals/{proposal_id}")
    def staff_proposal(proposal_id: str, user: Reading) -> dict:
        staff(user)
        with engine.connect() as conn:
            proposal = conn.execute(text("SELECT * FROM proposals WHERE id = :id"), {"id": proposal_id}).mappings()
            found = proposal.first()
            if found is None:
                raise _not_found()
            return reads.staff_proposal(conn, found, clock(), policy)

    @app.get("/api/staff/conversations/{conversation_id}")
    def staff_conversation(conversation_id: str, user: Reading) -> dict:
        staff(user)
        with engine.connect() as conn:
            found = reads.conversation(conn, conversation_id, clock(), policy)
            if found is None:
                raise _not_found()
            return {
                **found,
                "customer": reads.customer_contact(conn, found["customer_id"]),
                "history": reads.history(conn, conversation_id),
            }

    @app.post("/api/staff/proposals/{proposal_id}/decision")
    def decide_proposal(proposal_id: str, body: DecisionBody, user: Changing, background: BackgroundTasks) -> dict:
        status = decide(engine, staff(user), proposal_id, body.decision, clock(), policy, reason=body.reason)
        if agent is not None and status in ("approved", "rejected"):
            # The decision stored its notice; it is delivered after the answer is sent, or later if this fails.
            with engine.connect() as conn:
                conversation = conn.execute(
                    text("SELECT conversation_id FROM proposals WHERE id = :id"), {"id": proposal_id}
                ).scalar_one()
            background.add_task(deliver, conversation)
        return {"proposal_id": proposal_id, "status": status}

    @app.post("/api/staff/handoffs/{handoff_id}/take")
    def take(handoff_id: str, user: Changing) -> dict:
        take_handoff(engine, staff(user), handoff_id, clock())
        return {"handoff_id": handoff_id, "status": "taken"}

    @app.post("/api/staff/conversations/{conversation_id}/takeover", status_code=201)
    def take_over(conversation_id: str, user: Changing) -> dict:
        reason = "a staff member took over"
        return {"handoff_id": hand_off(engine, staff(user), conversation_id, reason, clock())}

    # Server-to-server payment webhook reconciliation (HMAC-SHA256 signed, fail-closed, idempotent)

    @app.post("/api/webhooks/payments")
    async def payment_webhook(
        request: Request,
        x_payment_signature: Annotated[str | None, Header()] = None,
    ) -> dict:
        if not payment_webhook_secret:
            raise HTTPException(503, "payment webhooks are not configured")
        now = wall_clock()
        if rate_limits is not None:
            rate_limit.check(
                engine,
                bucket="webhook_ip",
                key=rate_limit.client_ip(request),
                max_hits=rate_limits.webhook_per_ip,
                window_s=rate_limits.window_s,
                now=now,
                detail="too many webhook requests; please retry later",
            )
        raw = await request.body()
        if len(raw) > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "webhook payload too large")
        try:
            payments.verify_webhook_signature(
                raw,
                x_payment_signature,
                payment_webhook_secret,
                now=now,
                tolerance_s=webhook_tolerance_s,
            )
        except payments.WebhookSignatureError as err:
            raise HTTPException(401, str(err)) from err
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise HTTPException(422, "webhook payload must be valid UTF-8 JSON") from err
        try:
            return payments.reconcile_webhook(engine, payload, clock())
        except payments.WebhookPayloadError as err:
            raise HTTPException(422, str(err)) from err

    return app
