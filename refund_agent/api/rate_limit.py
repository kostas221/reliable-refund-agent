"""Atomic fixed-window rate limiting backed by PostgreSQL (migration 0011).

Shared across restarts and multiple worker instances without adding Redis: a single atomic
`INSERT ... ON CONFLICT DO UPDATE SET hits = rate_limits.hits + 1 RETURNING hits` increments and reads the counter
in one round-trip, and old windows are lazily pruned on the first hit of each new window.

Blocked (429) attempts still count toward the window so hammering an endpoint keeps it throttled instead of
slipping through on retry, and the response includes an exact `Retry-After` header in seconds.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import Engine, text


@dataclass(frozen=True)
class RateLimits:
    """Fixed-window ceilings applied to the HTTP sign-in, customer chat, and payment webhook doors."""

    sign_in_per_ip: int = 30
    sign_in_per_email: int = 10
    chat_per_customer: int = 20
    webhook_per_ip: int = 120
    window_s: int = 60


DEFAULT_RATE_LIMITS = RateLimits()


def key_hash(value: str) -> str:
    """Hash PII keys (such as normalized emails) before storing them in rate_limits."""
    return hashlib.sha256(value.strip().lower().encode()).hexdigest()


def client_ip(request: Request) -> str:
    """The direct peer IP seen by FastAPI (never trusts unvalidated X-Forwarded-For headers)."""
    return request.client.host if request.client and request.client.host else "unknown"


def check(
    engine: Engine,
    *,
    bucket: str,
    key: str,
    max_hits: int,
    window_s: int,
    now: datetime,
    detail: str,
) -> None:
    """Atomically increment `(bucket, key)` for the current fixed window and raise HTTP 429 if over `max_hits`."""
    if max_hits <= 0 or window_s <= 0:
        return
    epoch = int(now.timestamp())
    window_start = epoch - (epoch % window_s)
    with engine.begin() as conn:
        hits = conn.execute(
            text(
                "INSERT INTO rate_limits (bucket, key, window_start, hits) "
                "VALUES (:bucket, :key, :window_start, 1) "
                "ON CONFLICT (bucket, key, window_start) "
                "DO UPDATE SET hits = rate_limits.hits + 1 "
                "RETURNING hits"
            ),
            {"bucket": bucket, "key": key, "window_start": window_start},
        ).scalar_one()
        if hits == 1:
            conn.execute(
                text("DELETE FROM rate_limits WHERE bucket = :bucket AND window_start < :cutoff"),
                {"bucket": bucket, "cutoff": window_start - window_s},
            )
    if hits > max_hits:
        retry_after = max(1, window_start + window_s - epoch)
        raise HTTPException(429, detail=detail, headers={"Retry-After": str(retry_after)})
