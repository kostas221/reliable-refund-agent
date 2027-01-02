"""Two-phase asynchronous payment execution: Transactional Outbox + Payment Gateways + Signed Webhook Reconciliation.

In production, refunding money is a two-phase distributed protocol, not a local database insert:
1. Phase 1 (atomic DB commit): `refunds.execute()` commits `refund_operations`, `ledger_lines`, and one
   `payment_outbox` row (migration 0012) in a single ACID transaction, eliminating dual-write loss on crash.
2. Phase 2a (outbox dispatch): `dispatch_outbox()` claims pending rows across multiple worker instances via
   `FOR UPDATE SKIP LOCKED` + lease expiry, and sends each payout to a `PaymentGateway` (`SimulatedPaymentGateway`
   or `StripePaymentGateway`) with a deterministic `Idempotency-Key` derived from `operation_id`. If a worker
   crashes after the gateway accepts the refund and before PostgreSQL commits the acknowledgement, lease expiry
   retries with the exact same `Idempotency-Key` so the gateway returns the existing refund ID without double payout.
3. Phase 2b (signed webhook reconciliation): `POST /api/webhooks/payments` verifies the HMAC-SHA256
   `X-Payment-Signature` header (`t=<ts>,v1=<hex>`) with replay-window tolerance, deduplicates `event_id`
   atomically in append-only `payment_webhook_events`, enforces terminal-state monotonicity (`succeeded` can never
   be downgraded by a late/out-of-order `failed` event), and reconciles even early webhooks arriving before the
   outbox worker commits `external_refund_id`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from sqlalchemy import Engine, text

log = logging.getLogger("refund_agent.payments")

SIGNATURE_HEADER = "X-Payment-Signature"
DEFAULT_LEASE_SECONDS = 60.0
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_WEBHOOK_TOLERANCE_S = 300

ExternalStatus = Literal["submitted", "succeeded", "failed"]


def failpoint(point: str, key: str) -> None:
    """Fault-injection hook for tests (same pattern as refunds.failpoint): no-op in production."""
    return None


class GatewayTransientError(Exception):
    """Retryable upstream failure (timeout, network drop, HTTP 429 or 5xx)."""


class GatewayPermanentError(Exception):
    """Non-retryable upstream refusal (HTTP 4xx invalid charge, unsupported currency, etc.)."""


class WebhookSignatureError(Exception):
    """Missing, malformed, expired, or invalid HMAC-SHA256 webhook signature."""


class WebhookPayloadError(Exception):
    """Malformed or inconsistent webhook event payload."""


@dataclass(frozen=True)
class GatewayResult:
    external_refund_id: str
    status: ExternalStatus
    failure_reason: str | None = None


class PaymentGateway(Protocol):
    mode_name: str

    def create_refund(
        self,
        *,
        idempotency_key: str,
        payment_id: str,
        amount_minor: int,
        currency: str,
        metadata: dict[str, str],
    ) -> GatewayResult: ...


class SimulatedPaymentGateway:
    """Deterministic local 2-phase payment processor with Stripe-style idempotency-key deduplication."""

    mode_name = "simulated"

    def __init__(
        self,
        *,
        async_settlement: bool = True,
        fail_next_transient: int = 0,
        permanent_failure: str | None = None,
    ) -> None:
        self.async_settlement = async_settlement
        self._fail_next_transient = fail_next_transient
        self._permanent_failure = permanent_failure
        self._lock = threading.Lock()
        self._by_key: dict[str, GatewayResult] = {}
        self.total_calls = 0
        self.unique_payouts = 0
        self.calls: list[dict[str, Any]] = []

    def create_refund(
        self,
        *,
        idempotency_key: str,
        payment_id: str,
        amount_minor: int,
        currency: str,
        metadata: dict[str, str],
    ) -> GatewayResult:
        with self._lock:
            self.total_calls += 1
            self.calls.append(
                {
                    "idempotency_key": idempotency_key,
                    "payment_id": payment_id,
                    "amount_minor": amount_minor,
                    "currency": currency,
                    "metadata": dict(metadata),
                }
            )
            if idempotency_key in self._by_key:
                return self._by_key[idempotency_key]
            if self._fail_next_transient > 0:
                self._fail_next_transient -= 1
                raise GatewayTransientError("simulated payment gateway 503 unavailable")
            if self._permanent_failure is not None:
                raise GatewayPermanentError(self._permanent_failure)
            digest = hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]
            status: ExternalStatus = "submitted" if self.async_settlement else "succeeded"
            result = GatewayResult(external_refund_id=f"sim_re_{digest}", status=status)
            self._by_key[idempotency_key] = result
            self.unique_payouts += 1
            return result


def _urllib_transport(req: urllib.request.Request, timeout_s: float) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise GatewayTransientError(f"stripe transport error: {err}") from err


class StripePaymentGateway:
    """Stripe Refund API connector (`POST /v1/refunds`) with deterministic `Idempotency-Key` header.

    Refuses live keys (`sk_live_...`) unless `allow_live=True` is passed explicitly, preventing accidental
    real-money charges in local demos or tests.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.stripe.com",
        allow_live: bool = False,
        timeout_s: float = 15.0,
        transport: Callable[[urllib.request.Request, float], tuple[int, bytes]] | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("StripePaymentGateway requires a non-empty API key")
        if not allow_live and not api_key.startswith("sk_test_"):
            raise ValueError("StripePaymentGateway requires a test-mode sk_test_... key unless allow_live=True")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport or _urllib_transport
        self.mode_name = "stripe_live" if allow_live and not api_key.startswith("sk_test_") else "stripe_test"

    def create_refund(
        self,
        *,
        idempotency_key: str,
        payment_id: str,
        amount_minor: int,
        currency: str,
        metadata: dict[str, str],
    ) -> GatewayResult:
        id_field = "charge" if payment_id.startswith("ch_") else "payment_intent"
        form: dict[str, str] = {id_field: payment_id, "amount": str(amount_minor)}
        for k, v in metadata.items():
            form[f"metadata[{k}]"] = str(v)
        encoded = urllib.parse.urlencode(form).encode()
        req = urllib.request.Request(
            f"{self._base_url}/v1/refunds",
            data=encoded,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Idempotency-Key": idempotency_key,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        status_code, raw = self._transport(req, self._timeout_s)
        if status_code == 429 or status_code >= 500:
            raise GatewayTransientError(f"stripe HTTP {status_code}: {raw.decode('utf-8', errors='replace')[:300]}")
        if status_code < 200 or status_code >= 300:
            raise GatewayPermanentError(f"stripe HTTP {status_code}: {raw.decode('utf-8', errors='replace')[:300]}")
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise GatewayTransientError(f"stripe returned unreadable JSON: {err}") from err
        ext_id = body.get("id")
        if not isinstance(ext_id, str) or not ext_id:
            raise GatewayTransientError("stripe response missing refund id")
        raw_status = str(body.get("status") or "pending").lower()
        if raw_status == "succeeded":
            mapped: ExternalStatus = "succeeded"
        elif raw_status in ("failed", "canceled"):
            mapped = "failed"
        else:
            mapped = "submitted"
        reason = body.get("failure_reason")
        return GatewayResult(
            external_refund_id=ext_id,
            status=mapped,
            failure_reason=str(reason) if reason else None,
        )


def _claim_next_outbox(
    engine: Engine,
    *,
    now: datetime,
    claim_until: datetime,
    worker: str,
    max_attempts: int,
    skip_ids: set[str],
) -> dict[str, Any] | None:
    params: dict[str, object] = {
        "max_attempts": max_attempts,
        "now": now,
        "claim_until": claim_until,
        "worker": worker,
    }
    skip_clause = ""
    if skip_ids:
        skip_clause = "AND NOT (id = ANY(CAST(:skip_ids AS text[]))) "
        params["skip_ids"] = sorted(skip_ids)
    sql = (
        "WITH candidate AS ("
        "    SELECT id FROM payment_outbox "
        "    WHERE status = 'pending' AND attempts < :max_attempts "
        "    AND (claimed_until IS NULL OR claimed_until <= :now) "
        f"    {skip_clause}"
        "    ORDER BY created_at, id "
        "    FOR UPDATE SKIP LOCKED "
        "    LIMIT 1"
        ") "
        "UPDATE payment_outbox o "
        "SET claimed_until = :claim_until, claimed_by = :worker "
        "FROM candidate c "
        "WHERE o.id = c.id "
        "RETURNING o.id, o.operation_id, o.proposal_id, o.idempotency_key, o.payment_id, o.amount_minor, o.currency"
    )
    with engine.begin() as conn:
        row = conn.execute(text(sql), params).mappings().first()
    return None if row is None else dict(row)


def _record_dispatch_success(
    engine: Engine,
    row: dict[str, Any],
    result: GatewayResult,
    now: datetime,
) -> None:
    with engine.begin() as conn:
        op = (
            conn.execute(
                text(
                    "SELECT id, proposal_id, external_status, external_refund_id, settled_at, external_error "
                    "FROM refund_operations WHERE id = :op FOR UPDATE"
                ),
                {"op": row["operation_id"]},
            )
            .mappings()
            .one()
        )
        # Preserve terminal 'succeeded' if an early webhook won the race before dispatch returned.
        if op["external_status"] == "succeeded":
            final_status = "succeeded"
            final_ext_id = op["external_refund_id"] or result.external_refund_id
            final_settled = op["settled_at"] or now
            final_error = None
        else:
            final_status = result.status
            final_ext_id = op["external_refund_id"] or result.external_refund_id
            final_settled = op["settled_at"] or (now if final_status in ("succeeded", "failed") else None)
            final_error = result.failure_reason if final_status == "failed" else None

        conn.execute(
            text(
                "UPDATE refund_operations "
                "SET external_status = :status, external_refund_id = :ext_id, "
                "    settled_at = :settled_at, external_error = :err "
                "WHERE id = :op"
            ),
            {
                "status": final_status,
                "ext_id": final_ext_id,
                "settled_at": final_settled,
                "err": final_error,
                "op": row["operation_id"],
            },
        )
        conn.execute(
            text(
                "UPDATE payment_outbox "
                "SET status = :status, external_refund_id = :ext_id, attempts = attempts + 1, "
                "    dispatched_at = coalesce(dispatched_at, :now), settled_at = :settled_at, "
                "    claimed_until = NULL, claimed_by = NULL, last_error = :err "
                "WHERE id = :id"
            ),
            {
                "status": final_status,
                "ext_id": final_ext_id,
                "now": now,
                "settled_at": final_settled,
                "err": final_error,
                "id": row["id"],
            },
        )
        conn.execute(
            text(
                "INSERT INTO audit_events "
                "(at, actor_type, actor_id, proposal_id, operation_id, event, outcome, details) "
                "VALUES (:at, 'system', 'payment_outbox', :proposal, :op, 'payment_dispatch', 'committed', "
                "CAST(:details AS jsonb))"
            ),
            {
                "at": now,
                "proposal": row["proposal_id"],
                "op": row["operation_id"],
                "details": json.dumps(
                    {
                        "external_refund_id": final_ext_id,
                        "external_status": final_status,
                        "idempotency_key": row["idempotency_key"],
                    }
                ),
            },
        )


def _record_dispatch_transient(engine: Engine, row: dict[str, Any], error: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE payment_outbox "
                "SET attempts = attempts + 1, claimed_until = NULL, claimed_by = NULL, last_error = :err "
                "WHERE id = :id AND status = 'pending'"
            ),
            {"id": row["id"], "err": error[:500]},
        )


def _record_dispatch_permanent(engine: Engine, row: dict[str, Any], error: str, now: datetime) -> None:
    reason = error[:500]
    with engine.begin() as conn:
        op = (
            conn.execute(
                text("SELECT external_status FROM refund_operations WHERE id = :op FOR UPDATE"),
                {"op": row["operation_id"]},
            )
            .mappings()
            .one()
        )
        if op["external_status"] == "succeeded":
            return
        conn.execute(
            text(
                "UPDATE refund_operations "
                "SET external_status = 'failed', settled_at = coalesce(settled_at, :now), external_error = :err "
                "WHERE id = :op"
            ),
            {"op": row["operation_id"], "now": now, "err": reason},
        )
        conn.execute(
            text(
                "UPDATE payment_outbox "
                "SET status = 'failed', attempts = attempts + 1, settled_at = coalesce(settled_at, :now), "
                "    claimed_until = NULL, claimed_by = NULL, last_error = :err "
                "WHERE id = :id"
            ),
            {"id": row["id"], "now": now, "err": reason},
        )
        conn.execute(
            text(
                "INSERT INTO audit_events "
                "(at, actor_type, actor_id, proposal_id, operation_id, event, outcome, reason, details) "
                "VALUES (:at, 'system', 'payment_outbox', :proposal, :op, 'payment_dispatch', 'rejected', "
                "'gateway_permanent_error', CAST(:details AS jsonb))"
            ),
            {
                "at": now,
                "proposal": row["proposal_id"],
                "op": row["operation_id"],
                "details": json.dumps({"error": reason, "idempotency_key": row["idempotency_key"]}),
            },
        )


def dispatch_outbox(
    engine: Engine,
    gateway: PaymentGateway,
    clock: Callable[[], datetime],
    *,
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    worker_id: str | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    limit: int = 20,
) -> int:
    """Claim and dispatch pending `payment_outbox` rows via `FOR UPDATE SKIP LOCKED`.

    Returns the number of rows successfully dispatched to the gateway in this pass.
    """
    worker = worker_id or f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tried: set[str] = set()
    dispatched = 0
    for _ in range(limit):
        now = clock()
        row = _claim_next_outbox(
            engine,
            now=now,
            claim_until=now + timedelta(seconds=lease_seconds),
            worker=worker,
            max_attempts=max_attempts,
            skip_ids=tried,
        )
        if row is None:
            break
        tried.add(row["id"])
        try:
            result = gateway.create_refund(
                idempotency_key=row["idempotency_key"],
                payment_id=row["payment_id"],
                amount_minor=row["amount_minor"],
                currency=row["currency"],
                metadata={"operation_id": row["operation_id"], "proposal_id": row["proposal_id"]},
            )
        except GatewayTransientError as err:
            log.warning("payment outbox %s transient failure: %s", row["id"], err)
            _record_dispatch_transient(engine, row, str(err))
            continue
        except GatewayPermanentError as err:
            log.error("payment outbox %s permanent failure: %s", row["id"], err)
            _record_dispatch_permanent(engine, row, str(err), clock())
            continue
        failpoint("after_gateway", row["operation_id"])
        _record_dispatch_success(engine, row, result, clock())
        dispatched += 1
    return dispatched


def sign_webhook_payload(payload: bytes, secret: str, timestamp: int) -> str:
    """Create a Stripe-compatible `t=<ts>,v1=<hmac_sha256_hex>` signature header over raw bytes."""
    signed = f"{timestamp}.".encode() + payload
    sig = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={sig}"


def verify_webhook_signature(
    payload: bytes,
    header: str | None,
    secret: str,
    *,
    now: datetime,
    tolerance_s: int = DEFAULT_WEBHOOK_TOLERANCE_S,
) -> int:
    """Verify `X-Payment-Signature` in constant time and reject stale/replayed timestamps (fail-closed)."""
    if not secret:
        raise WebhookSignatureError("webhook secret is not configured")
    if not header or not header.strip():
        raise WebhookSignatureError(f"missing {SIGNATURE_HEADER} header")
    timestamp: int | None = None
    signatures: list[str] = []
    for part in header.split(","):
        piece = part.strip()
        if "=" not in piece:
            continue
        k, v = piece.split("=", 1)
        k, v = k.strip(), v.strip()
        if k == "t":
            try:
                timestamp = int(v)
            except ValueError as err:
                raise WebhookSignatureError("invalid webhook signature timestamp") from err
        elif k == "v1" and v:
            signatures.append(v)
    if timestamp is None or not signatures:
        raise WebhookSignatureError("malformed webhook signature header")
    age = abs(int(now.timestamp()) - timestamp)
    if age > tolerance_s:
        raise WebhookSignatureError(f"webhook signature timestamp outside tolerance ({age}s > {tolerance_s}s)")
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise WebhookSignatureError("invalid webhook signature")
    return timestamp


def _parse_webhook_event(
    event: dict[str, Any],
) -> tuple[str, str, str, str | None, str | None, ExternalStatus, str | None]:
    if not isinstance(event, dict):
        raise WebhookPayloadError("webhook payload must be a JSON object")
    event_id = event.get("id")
    event_type = event.get("type")
    data = event.get("data")
    if not isinstance(event_id, str) or not event_id.strip():
        raise WebhookPayloadError("webhook event missing non-empty id")
    if not isinstance(event_type, str) or event_type not in ("refund.succeeded", "refund.failed", "refund.updated"):
        raise WebhookPayloadError(f"unsupported webhook event type {event_type!r}")
    if not isinstance(data, dict):
        raise WebhookPayloadError("webhook event missing data object")
    ext_id = data.get("external_refund_id") or data.get("id")
    if ext_id is not None and (not isinstance(ext_id, str) or not ext_id.strip()):
        raise WebhookPayloadError("invalid external_refund_id in webhook data")
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    op_id = data.get("operation_id") or metadata.get("operation_id")
    if op_id is not None and (not isinstance(op_id, str) or not op_id.strip()):
        raise WebhookPayloadError("invalid operation_id in webhook data")
    if ext_id is None and op_id is None:
        raise WebhookPayloadError("webhook data must include external_refund_id or operation_id")
    if event_type == "refund.succeeded":
        target: ExternalStatus = "succeeded"
    elif event_type == "refund.failed":
        target = "failed"
    else:
        raw_status = str(data.get("status") or "").lower()
        if raw_status == "succeeded":
            target = "succeeded"
        elif raw_status in ("failed", "canceled"):
            target = "failed"
        elif raw_status in ("pending", "submitted"):
            target = "submitted"
        else:
            raise WebhookPayloadError(f"unsupported refund.updated status {raw_status!r}")
    provider = str(event.get("provider") or "payment_gateway")[:64]
    failure_reason = data.get("failure_reason")
    reason_str = str(failure_reason)[:500] if failure_reason else None
    return event_id.strip(), provider, event_type, ext_id, op_id, target, reason_str


def reconcile_webhook(engine: Engine, event: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Idempotently reconcile a verified payment webhook against `refund_operations` and `payment_outbox`.

    Guarantees:
    - Exact-once deduplication by `event_id` in append-only `payment_webhook_events`.
    - Terminal monotonicity: once `refund_operations.external_status == 'succeeded'`, later `failed` or
      `submitted` webhooks are logged as `ignored_terminal` and never downgrade settlement state.
    - Early-webhook safety: if a webhook arrives before `dispatch_outbox` commits `external_refund_id`,
      fallback lookup by `operation_id` binds `external_refund_id` and settles atomically.
    """
    event_id, provider, event_type, ext_id, op_id, target, failure_reason = _parse_webhook_event(event)
    with engine.begin() as conn:
        op = None
        if ext_id is not None:
            op = (
                conn.execute(
                    text(
                        "SELECT id, proposal_id, external_status, external_refund_id, settled_at "
                        "FROM refund_operations WHERE external_refund_id = :ext_id FOR UPDATE"
                    ),
                    {"ext_id": ext_id},
                )
                .mappings()
                .first()
            )
        if op is None and op_id is not None:
            op = (
                conn.execute(
                    text(
                        "SELECT id, proposal_id, external_status, external_refund_id, settled_at "
                        "FROM refund_operations WHERE id = :op_id FOR UPDATE"
                    ),
                    {"op_id": op_id},
                )
                .mappings()
                .first()
            )
            if op is not None and op["external_refund_id"] and ext_id and op["external_refund_id"] != ext_id:
                raise WebhookPayloadError(
                    f"operation {op['id']} is already bound to external refund {op['external_refund_id']}"
                )

        if op is None:
            inserted = conn.execute(
                text(
                    "INSERT INTO payment_webhook_events "
                    "(event_id, provider, event_type, external_refund_id, operation_id, received_at, outcome) "
                    "VALUES (:event_id, :provider, :event_type, :ext_id, NULL, :now, 'unmatched') "
                    "ON CONFLICT (event_id) DO NOTHING RETURNING event_id"
                ),
                {
                    "event_id": event_id,
                    "provider": provider,
                    "event_type": event_type,
                    "ext_id": ext_id,
                    "now": now,
                },
            ).scalar()
            if inserted is None:
                return {"status": "duplicate", "event_id": event_id}
            return {"status": "unmatched", "event_id": event_id}

        downgrade = op["external_status"] == "succeeded" and target != "succeeded"
        outcome = "ignored_terminal" if downgrade else "applied"
        inserted = conn.execute(
            text(
                "INSERT INTO payment_webhook_events "
                "(event_id, provider, event_type, external_refund_id, operation_id, received_at, outcome) "
                "VALUES (:event_id, :provider, :event_type, :ext_id, :op_id, :now, :outcome) "
                "ON CONFLICT (event_id) DO NOTHING RETURNING event_id"
            ),
            {
                "event_id": event_id,
                "provider": provider,
                "event_type": event_type,
                "ext_id": ext_id or op["external_refund_id"],
                "op_id": op["id"],
                "now": now,
                "outcome": outcome,
            },
        ).scalar()
        if inserted is None:
            return {"status": "duplicate", "event_id": event_id, "operation_id": op["id"]}

        if downgrade:
            return {
                "status": "ignored_terminal",
                "event_id": event_id,
                "operation_id": op["id"],
                "external_status": op["external_status"],
            }

        bound_ext_id = op["external_refund_id"] or ext_id
        settled_at = op["settled_at"] or (now if target in ("succeeded", "failed") else None)
        err = failure_reason if target == "failed" else None
        conn.execute(
            text(
                "UPDATE refund_operations "
                "SET external_status = :status, external_refund_id = :ext_id, "
                "    settled_at = :settled_at, external_error = :err "
                "WHERE id = :op_id"
            ),
            {"status": target, "ext_id": bound_ext_id, "settled_at": settled_at, "err": err, "op_id": op["id"]},
        )
        conn.execute(
            text(
                "UPDATE payment_outbox "
                "SET status = :status, external_refund_id = coalesce(external_refund_id, :ext_id), "
                "    settled_at = coalesce(settled_at, :settled_at), "
                "    claimed_until = NULL, claimed_by = NULL, last_error = :err "
                "WHERE operation_id = :op_id"
            ),
            {"status": target, "ext_id": bound_ext_id, "settled_at": settled_at, "err": err, "op_id": op["id"]},
        )
        conn.execute(
            text(
                "INSERT INTO audit_events "
                "(at, actor_type, actor_id, proposal_id, operation_id, event, outcome, details) "
                "VALUES (:at, 'system', :provider, :proposal, :op_id, 'payment_webhook', 'committed', "
                "CAST(:details AS jsonb))"
            ),
            {
                "at": now,
                "provider": provider,
                "proposal": op["proposal_id"],
                "op_id": op["id"],
                "details": json.dumps(
                    {
                        "event_id": event_id,
                        "event_type": event_type,
                        "external_status": target,
                        "external_refund_id": bound_ext_id,
                    }
                ),
            },
        )
        return {
            "status": "applied",
            "event_id": event_id,
            "operation_id": op["id"],
            "external_status": target,
            "external_refund_id": bound_ext_id,
        }
