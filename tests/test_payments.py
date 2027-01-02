"""Offline unit tests for payment gateways and HMAC-SHA256 webhook signature verification."""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime

import pytest

from refund_agent.payments import (
    GatewayPermanentError,
    GatewayTransientError,
    SimulatedPaymentGateway,
    StripePaymentGateway,
    WebhookSignatureError,
    sign_webhook_payload,
    verify_webhook_signature,
)

NOW = datetime(2027, 1, 2, 12, 0, 0, tzinfo=UTC)
TS = int(NOW.timestamp())
SECRET = "whsec_test_super_secret_key"


def test_stripe_gateway_refuses_live_key_without_explicit_opt_in():
    with pytest.raises(ValueError, match="sk_test_"):
        StripePaymentGateway("sk_live_not_allowed_by_default")
    live = StripePaymentGateway("sk_live_explicit", allow_live=True)
    assert live.mode_name == "stripe_live"


def test_stripe_gateway_sends_idempotency_key_and_maps_statuses():
    captured = []

    def fake_transport(req, timeout_s):
        captured.append((req.full_url, dict(req.header_items()), req.data, timeout_s))
        return 200, json.dumps({"id": "re_test_123", "status": "pending"}).encode()

    gw = StripePaymentGateway("sk_test_123", transport=fake_transport)
    assert gw.mode_name == "stripe_test"
    res = gw.create_refund(
        idempotency_key="payout-op-1",
        payment_id="pi_999",
        amount_minor=4990,
        currency="BRL",
        metadata={"operation_id": "op-1", "proposal_id": "prop-1"},
    )
    assert (res.external_refund_id, res.status, res.failure_reason) == ("re_test_123", "submitted", None)
    url, headers, data, _ = captured[0]
    assert url == "https://api.stripe.com/v1/refunds"
    assert headers["Authorization"] == "Bearer sk_test_123"
    assert headers["Idempotency-key"] == "payout-op-1"
    parsed = urllib.parse.parse_qs(data.decode())
    assert parsed["payment_intent"] == ["pi_999"]
    assert parsed["amount"] == ["4990"]
    assert parsed["metadata[operation_id]"] == ["op-1"]


def test_stripe_gateway_uses_charge_field_for_ch_ids_and_classifies_errors():
    seen = []

    def transient(req, timeout_s):
        seen.append(urllib.parse.parse_qs(req.data.decode()))
        return 503, b'{"error": "overloaded"}'

    gw_503 = StripePaymentGateway("sk_test_123", transport=transient)
    with pytest.raises(GatewayTransientError, match="503"):
        gw_503.create_refund(idempotency_key="k1", payment_id="ch_abc", amount_minor=100, currency="BRL", metadata={})
    assert seen[0]["charge"] == ["ch_abc"]

    gw_400 = StripePaymentGateway("sk_test_123", transport=lambda req, t: (400, b'{"error": "already_refunded"}'))
    with pytest.raises(GatewayPermanentError, match="400"):
        gw_400.create_refund(idempotency_key="k2", payment_id="pi_abc", amount_minor=100, currency="BRL", metadata={})


def test_simulated_gateway_deduplicates_retries_by_idempotency_key():
    gw = SimulatedPaymentGateway(async_settlement=True)
    first = gw.create_refund(
        idempotency_key="payout-1", payment_id="p1", amount_minor=4990, currency="BRL", metadata={}
    )
    second = gw.create_refund(
        idempotency_key="payout-1", payment_id="p1", amount_minor=4990, currency="BRL", metadata={}
    )
    assert first == second
    assert (gw.total_calls, gw.unique_payouts) == (2, 1)


def test_webhook_signature_round_trip_rotation_and_rejection():
    body = b'{"id":"evt_1","type":"refund.succeeded","data":{"external_refund_id":"sim_re_1"}}'
    header = sign_webhook_payload(body, SECRET, TS)
    assert verify_webhook_signature(body, header, SECRET, now=NOW) == TS

    # Supports multiple v1 signatures (secret rotation).
    rotated = f"t={TS},v1=deadbeef,{header.split(',', 1)[1]}"
    assert verify_webhook_signature(body, rotated, SECRET, now=NOW) == TS

    # Rejects tampered payload, wrong secret, missing header, and stale/future replay timestamps.
    with pytest.raises(WebhookSignatureError, match="invalid webhook signature"):
        verify_webhook_signature(body + b" ", header, SECRET, now=NOW)
    with pytest.raises(WebhookSignatureError, match="invalid webhook signature"):
        verify_webhook_signature(body, header, "wrong_secret", now=NOW)
    with pytest.raises(WebhookSignatureError, match="missing"):
        verify_webhook_signature(body, None, SECRET, now=NOW)
    stale = sign_webhook_payload(body, SECRET, TS - 301)
    with pytest.raises(WebhookSignatureError, match="outside tolerance"):
        verify_webhook_signature(body, stale, SECRET, now=NOW)
    future = sign_webhook_payload(body, SECRET, TS + 301)
    with pytest.raises(WebhookSignatureError, match="outside tolerance"):
        verify_webhook_signature(body, future, SECRET, now=NOW)
