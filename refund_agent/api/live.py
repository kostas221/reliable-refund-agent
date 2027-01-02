"""The live-model mode of the server: what a paid session may spend, and how it stops (closing plan of
2026-10-31, section 3; outside critique of 2026-11-01; hardened for multi-instance PostgreSQL in v1.5).

For the project owner, who starts every paid session, and for anyone checking what one can spend. The default server
plays a fixed script and needs no key (mock mode). Started with --live, it serves the evaluated agent instead: the
same backend, tools, approvals and database, with the model behind OpenAIResponses.

- One shared budget across every worker/replica. Each attempt atomically reserves its worst-case cost in PostgreSQL
  (`model_spend_reservations`, migration 0011) under a transaction-scoped advisory lock (`pg_advisory_xact_lock`),
  checking `sum(model_spend) + sum(active reservations) + worst_case <= limit_usd`. Two replicas racing for the last
  room cannot slip past the cap together.
- Atomic settle. When an attempt ends, its reservation is marked `settled_at` and its actual cost is inserted into
  `model_spend` (migration 0010) in the same ACID transaction — no gap and no double-count. If a worker crashes hard
  mid-request, its reservation expires automatically after `reservation_ttl_s`.
- A stop is a pause. When the budget or the provider's credit stops a call, nothing stored is lost: the customer's
  message, the proposal cards and every staff decision stay as they are, and the screens say the agent is paused.
"""

from __future__ import annotations

import hashlib
import logging
import struct
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Engine, text

from refund_agent.agent.costs import Budget, BudgetExceeded
from refund_agent.agent.notices import MAX_ATTEMPTS

log = logging.getLogger("refund_agent.live")

# The most one paid session may be given: the pilot's limit (plan section 12).
MOST_USD = 5.0
DEFAULT_RESERVATION_TTL_S = 180.0
# Fixed domain-separated 64-bit advisory lock key for budget reservations/settlements.
BUDGET_LOCK_KEY = struct.unpack(">q", hashlib.blake2b(b"refund_agent:budget:global", digest_size=8).digest())[0]


def _dec(value: float | Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def spent_before(engine: Engine) -> dict[str, float]:
    """What the model attempts recorded in this database cost, by role, and the uncertain part of it."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT role, coalesce(sum(usd), 0), coalesce(sum(usd) FILTER (WHERE uncertain), 0) "
                "FROM model_spend GROUP BY role"
            )
        ).all()
    spent = {role: float(usd) for role, usd, _ in rows}
    spent["uncertain"] = sum(float(uncertain) for _, _, uncertain in rows)
    return spent


def recorder(engine: Engine, wall_clock: Callable[[], datetime] | None = None) -> Callable[[str, float, bool], None]:
    """Write each settled attempt to model_spend. A failed write is logged, never raised: the attempt was billed
    whatever happens here, and the budget in memory still counts it."""
    now = wall_clock or (lambda: datetime.now(UTC))

    def record(role: str, usd: float, uncertain: bool) -> None:
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO model_spend (id, at, role, usd, uncertain) "
                        "VALUES (:id, :at, :role, :usd, :uncertain)"
                    ),
                    {"id": uuid.uuid4().hex, "at": now(), "role": role, "usd": _dec(usd), "uncertain": uncertain},
                )
        except Exception:
            log.exception("an attempt's cost ($%.6f) could not be written to model_spend", usd)

    return record


class DatabaseBudget(Budget):
    """PostgreSQL-backed Budget that enforces one atomic USD cap across threads, restarts, and multiple replicas."""

    def __init__(
        self,
        engine: Engine,
        limit_usd: float,
        *,
        wall_clock: Callable[[], datetime] | None = None,
        reservation_ttl_s: float = DEFAULT_RESERVATION_TTL_S,
    ) -> None:
        self._engine = engine
        self._wall_clock = wall_clock or (lambda: datetime.now(UTC))
        self._reservation_ttl = timedelta(seconds=reservation_ttl_s)
        self.limit_usd = float(limit_usd)
        self.requests = 0
        self.overrun: str | None = None
        self.last_stop: str | None = None
        self.record = None
        self._lock = threading.Lock()
        self._pending: list[tuple[int, str, float]] = []

    def _pop_reservation(self, reserved: float | None) -> str | None:
        """Pop the matching in-flight reservation ID for settle(), preferring the current thread."""
        if reserved is None:
            return None
        tid = threading.get_ident()
        with self._lock:
            for match in (
                lambda item: item[0] == tid and item[2] == reserved,
                lambda item: item[2] == reserved,
                lambda item: item[0] == tid,
            ):
                for idx in range(len(self._pending) - 1, -1, -1):
                    if match(self._pending[idx]):
                        return self._pending.pop(idx)[1]
            return self._pending.pop()[1] if self._pending else None

    def _totals(self, conn, now: datetime) -> tuple[Decimal, Decimal, Decimal]:
        row = (
            conn.execute(
                text(
                    "SELECT "
                    "coalesce((SELECT sum(usd) FROM model_spend), 0) AS spent_usd, "
                    "coalesce((SELECT sum(usd) FROM model_spend WHERE uncertain), 0) AS uncertain_usd, "
                    "coalesce(("
                    "    SELECT sum(worst_case_usd) FROM model_spend_reservations "
                    "    WHERE settled_at IS NULL AND expires_at > :now"
                    "), 0) AS held_usd"
                ),
                {"now": now},
            )
            .mappings()
            .one()
        )
        return _dec(row["spent_usd"]), _dec(row["uncertain_usd"]), _dec(row["held_usd"])

    @property
    def spent_usd(self) -> float:
        with self._engine.connect() as conn:
            spent, _, _ = self._totals(conn, self._wall_clock())
        return float(spent)

    @property
    def uncertain_usd(self) -> float:
        with self._engine.connect() as conn:
            _, uncertain, _ = self._totals(conn, self._wall_clock())
        return float(uncertain)

    @property
    def held_usd(self) -> float:
        with self._engine.connect() as conn:
            _, _, held = self._totals(conn, self._wall_clock())
        return float(held)

    @property
    def by_role(self) -> dict[str, float]:
        totals = spent_before(self._engine)
        totals.pop("uncertain", None)
        return totals

    @property
    def left_usd(self) -> float:
        with self._engine.connect() as conn:
            spent, _, held = self._totals(conn, self._wall_clock())
        return max(0.0, float(_dec(self.limit_usd) - spent - held))

    def reserve(self, worst_case_usd: float) -> str:
        """Atomically hold this attempt's worst case in PostgreSQL until settle() or TTL expiry."""
        with self._lock:
            if self.overrun:
                self.last_stop = f"no request is sent after one that cost more than its worst case: {self.overrun}"
                raise BudgetExceeded(self.last_stop)
            limit = _dec(self.limit_usd)
        worst = _dec(worst_case_usd)
        res_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK_KEY})
            now = self._wall_clock()
            spent, _, held = self._totals(conn, now)
            if spent + held + worst > limit:
                held_msg = f" and ${float(held):.4f} held by requests in flight" if held else ""
                stop = (
                    f"spent ${float(spent):.4f}{held_msg}; the next request could cost up to "
                    f"${worst_case_usd:.4f}, over the limit of ${float(limit):.2f}"
                )
                with self._lock:
                    self.last_stop = stop
                raise BudgetExceeded(stop)
            conn.execute(
                text(
                    "INSERT INTO model_spend_reservations (id, created_at, expires_at, worst_case_usd) "
                    "VALUES (:id, :created_at, :expires_at, :worst_case_usd)"
                ),
                {
                    "id": res_id,
                    "created_at": now,
                    "expires_at": now + self._reservation_ttl,
                    "worst_case_usd": worst,
                },
            )
        with self._lock:
            self.last_stop = None
            self._pending.append((threading.get_ident(), res_id, worst_case_usd))
        return res_id

    def settle(
        self,
        role: str,
        usd: float,
        *,
        uncertain: bool = False,
        reserved: float | None = None,
        reservation_id: str | None = None,
    ) -> None:
        """Atomically mark the in-flight reservation settled and append the billed attempt to model_spend."""
        if reservation_id is not None:
            res_id: str | None = reservation_id
            with self._lock:
                self._pending = [item for item in self._pending if item[1] != reservation_id]
        else:
            res_id = self._pop_reservation(reserved)
        if reserved is not None and usd > reserved:
            with self._lock:
                self.overrun = f"an attempt cost ${usd:.6f}, more than the ${reserved:.6f} reserved for it"
        try:
            with self._engine.begin() as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK_KEY})
                now = self._wall_clock()
                if res_id is not None:
                    conn.execute(
                        text(
                            "UPDATE model_spend_reservations SET settled_at = :now "
                            "WHERE id = :id AND settled_at IS NULL"
                        ),
                        {"now": now, "id": res_id},
                    )
                conn.execute(
                    text(
                        "INSERT INTO model_spend (id, at, role, usd, uncertain) "
                        "VALUES (:id, :at, :role, :usd, :uncertain)"
                    ),
                    {"id": uuid.uuid4().hex, "at": now, "role": role, "usd": _dec(usd), "uncertain": uncertain},
                )
        except Exception:
            log.exception("an attempt's cost ($%.6f) could not be settled in PostgreSQL", usd)
        with self._lock:
            self.requests += 1


def session_budget(
    engine: Engine,
    limit_usd: float,
    *,
    wall_clock: Callable[[], datetime] | None = None,
    reservation_ttl_s: float = DEFAULT_RESERVATION_TTL_S,
) -> DatabaseBudget:
    """The server's shared PostgreSQL-backed budget across threads, restarts, and replicas."""
    if not 0 < limit_usd <= MOST_USD:
        raise ValueError(f"the budget must be above 0 and at most ${MOST_USD:.2f}")
    return DatabaseBudget(engine, limit_usd, wall_clock=wall_clock, reservation_ttl_s=reservation_ttl_s)


def retry_stuck_notices(engine: Engine) -> int:
    """Give the staff decisions whose delivery to the agent failed MAX_ATTEMPTS times new attempts, and clear any
    stale worker lease left behind by an abrupt crash. Called when the owner starts the server again on the same
    database (--keep). Returns how many were reset."""
    with engine.begin() as conn:
        return conn.execute(
            text(
                "UPDATE agent_notices SET attempts = 0, claimed_until = NULL, claimed_by = NULL "
                "WHERE delivered_at IS NULL AND (attempts >= :most OR claimed_until IS NOT NULL)"
            ),
            {"most": MAX_ATTEMPTS},
        ).rowcount
