"""Durable reservations for isolated, signed campaign simulations on one host.

Each pool has its own signed limit. An expired lease permits another delivery
attempt but never refunds the reservation. A publisher must deduplicate deliveries
by (pool, request_id) if a worker crashes between delivery and settlement.
"""

import hashlib
import json
import math
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep, time_ns

from santashield.ad_signer import verify_manifest
from santashield.verify import canonical

_ORDER = "request_id, agent, cents, status, reason, attempts, receipt"
_MAX_CENTS = 2**53 - 1


def _names(*values: str) -> None:
    for value in values:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 128
            or not value.isprintable()
            or value != value.strip()
        ):
            raise ValueError("Expected a printable identifier without surrounding whitespace.")


def _wal(db: sqlite3.Connection) -> None:
    # Two processes can race to convert a new file. SQLite may report BUSY on
    # that lock upgrade immediately, before its regular busy timeout applies.
    until = monotonic() + 15
    while True:
        try:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise RuntimeError("A local WAL database is required.")
            return
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or monotonic() >= until:
                raise
            sleep(0.01)


def _get_pool(db: sqlite3.Connection, pool: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM budget_pools WHERE pool=?", (pool,)).fetchone()
    if row is None:
        raise KeyError("Unknown budget pool.")
    return row


def _snapshot(db: sqlite3.Connection, pool: str) -> dict:
    row = _get_pool(db, pool)
    orders = db.execute(f"SELECT {_ORDER} FROM budget_orders WHERE pool=? ORDER BY rowid", (pool,))
    return {
        "pool": pool,
        "scope": row["scope"],
        "cap_cents": row["cap_cents"],
        "reserved_cents": row["reserved_cents"],
        "committed_cents": row["committed_cents"],
        "available_cents": row["cap_cents"] - row["reserved_cents"] - row["committed_cents"],
        "revoked": bool(row["revoked"]),
        "orders": [dict(order) for order in orders],
    }


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path).absolute()
        with self._transaction(initialize=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS budget_pools (
                    pool TEXT PRIMARY KEY, pin TEXT NOT NULL, scope TEXT NOT NULL,
                    cap_cents INTEGER NOT NULL CHECK(cap_cents > 0),
                    reserved_cents INTEGER NOT NULL DEFAULT 0 CHECK(reserved_cents >= 0),
                    committed_cents INTEGER NOT NULL DEFAULT 0 CHECK(committed_cents >= 0),
                    revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0, 1)),
                    CHECK(reserved_cents + committed_cents <= cap_cents)
                ) STRICT
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS budget_orders (
                    pool TEXT NOT NULL REFERENCES budget_pools(pool),
                    request_id TEXT NOT NULL, agent TEXT NOT NULL,
                    cents INTEGER NOT NULL CHECK(cents > 0),
                    status TEXT NOT NULL CHECK(status IN ('reserved','leased','denied','committed')),
                    reason TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    worker TEXT, fence BLOB, expires_ns INTEGER, receipt TEXT,
                    PRIMARY KEY(pool, request_id),
                    CHECK((status='leased') = (fence IS NOT NULL)),
                    CHECK((status='leased') = (expires_ns IS NOT NULL)),
                    CHECK((status='committed') = (receipt IS NOT NULL))
                ) STRICT
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS budget_pending ON budget_orders(pool)
                WHERE status IN ('reserved','leased')
            """)

    @contextmanager
    def _transaction(self, *, initialize: bool = False, read_only: bool = False):
        # Explicit BEGIN/COMMIT. Closing an interrupted transaction rolls it back.
        with closing(sqlite3.connect(self.path, timeout=15, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            if initialize:
                _wal(db)
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")

    def open(self, pool: str, manifest: dict, pin: str) -> dict:
        _names(pool, pin)
        # Freeze the caller's input once. Verify and read the same signed bytes.
        try:
            raw = canonical(manifest)
            signed = json.loads(raw)
            if not verify_manifest(signed, pin):
                raise ValueError
        except ValueError, TypeError, RecursionError:
            raise ValueError("Expected a passing approval signed by the pinned key.") from None
        scope = hashlib.sha256(raw).hexdigest()
        cap = signed["payload"]["budget_cents"]
        with self._transaction() as db:
            db.execute(
                """INSERT INTO budget_pools(pool, pin, scope, cap_cents) VALUES(?,?,?,?)
                   ON CONFLICT(pool) DO NOTHING""",
                (pool, pin.lower(), scope, cap),
            )
            row = _get_pool(db, pool)
            if (row["pin"], row["scope"], row["cap_cents"]) != (pin.lower(), scope, cap):
                raise RuntimeError("Pool already bound to a different approval.")
            return _snapshot(db, pool)

    def reserve(self, pool: str, request_id: str, agent: str, cents: int) -> dict:
        _names(pool, request_id, agent)
        if type(cents) is not int or not 1 <= cents <= _MAX_CENTS:
            raise ValueError("Expected a positive, exact integer amount in cents.")
        with self._transaction() as db:
            row = _get_pool(db, pool)
            previous = db.execute(
                f"SELECT {_ORDER} FROM budget_orders WHERE pool=? AND request_id=?",
                (pool, request_id),
            ).fetchone()
            if previous is not None:
                if (previous["agent"], previous["cents"]) != (agent, cents):
                    raise RuntimeError("Request identifier already bound to another order.")
                return dict(previous)

            if row["revoked"]:
                status, reason = "denied", "revoked"
            elif cents > row["cap_cents"] - row["reserved_cents"] - row["committed_cents"]:
                status, reason = "denied", "budget_exceeded"
            else:
                status, reason = "reserved", ""
                db.execute(
                    "UPDATE budget_pools SET reserved_cents=reserved_cents+? WHERE pool=?",
                    (cents, pool),
                )
            result = db.execute(
                f"""INSERT INTO budget_orders(pool, request_id, agent, cents, status, reason)
                    VALUES(?,?,?,?,?,?) RETURNING {_ORDER}""",
                (pool, request_id, agent, cents, status, reason),
            ).fetchone()
            return dict(result)

    def take(self, pool: str, worker: str, ttl: float = 5.0) -> dict | None:
        _names(pool, worker)
        if type(ttl) not in (int, float) or not 0 < ttl <= 2**32:
            raise ValueError("Expected a positive finite lease duration in seconds.")
        with self._transaction() as db:
            if _get_pool(db, pool)["revoked"]:
                return None
            token = secrets.token_hex(32)
            fence = hashlib.sha256(token.encode()).digest()
            # Persist an absolute deadline shared by independently started processes.
            now = time_ns()
            row = db.execute(
                f"""UPDATE budget_orders SET status='leased', attempts=attempts+1,
                           worker=?, fence=?, expires_ns=?
                    WHERE rowid=(
                        SELECT rowid FROM budget_orders
                        WHERE pool=? AND status IN ('reserved','leased')
                              AND (status='reserved' OR expires_ns<=?)
                        ORDER BY rowid LIMIT 1
                    ) RETURNING {_ORDER}""",
                (worker, fence, now + math.ceil(ttl * 1_000_000_000), pool, now),
            ).fetchone()
            return None if row is None else dict(row) | {"token": token}

    def settle(self, pool: str, request_id: str, token: str, receipt: str) -> None:
        _names(pool, request_id, token)
        if type(receipt) is not str or not receipt.strip() or len(receipt.encode()) > 65_536:
            raise ValueError("Expected a nonempty receipt of at most 64 KiB.")
        fence = hashlib.sha256(token.encode()).digest()
        with self._transaction() as db:
            _get_pool(db, pool)
            # A worker already in flight can report its receipt after revocation.
            # Expired deliveries remain reserved pending reconciliation.
            row = db.execute(
                """UPDATE budget_orders
                   SET status='committed', receipt=?, fence=NULL, expires_ns=NULL
                   WHERE pool=? AND request_id=? AND status='leased' AND fence=? AND expires_ns>?
                   RETURNING cents""",
                (receipt, pool, request_id, fence, time_ns()),
            ).fetchone()
            if row is None:
                raise RuntimeError("Missing, expired or superseded lease.")
            db.execute(
                """UPDATE budget_pools SET reserved_cents=reserved_cents-?,
                   committed_cents=committed_cents+? WHERE pool=?""",
                (row["cents"], row["cents"], pool),
            )

    def revoke(self, pool: str) -> dict:
        _names(pool)
        with self._transaction() as db:
            db.execute("UPDATE budget_pools SET revoked=1 WHERE pool=?", (pool,))
            return _snapshot(db, pool)

    def snapshot(self, pool: str) -> dict:
        _names(pool)
        with self._transaction(read_only=True) as db:
            return _snapshot(db, pool)
