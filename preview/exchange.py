"""A local, durable simulated ad exchange, independent of the controller's ledger.

The sole delivery effect is a committed receipt row. One SQLite writer checks the
signed instruction and remaining pool budget, then records that effect. Receipts
are scoped by (pool, request_id), so a controller can retry after losing a reply.
Registration and revocation are trusted local operations. The database, issuer
and clock must be trusted. This simulator never contacts an advertising service.
"""

import hashlib
import json
import math
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from santashield.ad_signer import verify_manifest
from santashield.verify import _hex, canonical

AUDIENCE = "santashield-simulated-exchange-v1"
KIND = "simulated-delivery-v1"
_FIELDS = {"kind", "audience", "pool", "scope", "request_id", "agent", "cents", "expires_at_ms"}
_MAX_INTEGER = 2**53 - 1


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _identifier(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,127}", value):
        raise ValueError("Invalid exchange identifier.")


def _validate(payload: dict) -> None:
    if payload.keys() != _FIELDS or payload["kind"] != KIND or payload["audience"] != AUDIENCE:
        raise ValueError("Invalid exchange ticket or audience.")
    _identifier(payload["pool"])
    _identifier(payload["request_id"])
    agent = payload["agent"]
    if (
        not isinstance(agent, str)
        or not 1 <= len(agent) <= 128
        or not agent.isprintable()
        or agent != agent.strip()
    ):
        raise ValueError("Invalid agent name.")
    if _hex(payload["scope"], 32).hex() != payload["scope"]:
        raise ValueError("Invalid approval scope.")
    for key in ("cents", "expires_at_ms"):
        if type(payload[key]) is not int or not 0 < payload[key] <= _MAX_INTEGER:
            raise ValueError("Invalid ticket amount or expiry.")


class Issuer:
    """Keep signing material in the controller. Send only the signed ticket."""

    def __init__(self, seed: bytes | None = None):
        if seed is not None and (not isinstance(seed, bytes) or len(seed) != 32):
            raise ValueError("Expected a 32-byte signing seed.")
        self._key = (
            Ed25519PrivateKey.generate()
            if seed is None
            else Ed25519PrivateKey.from_private_bytes(seed)
        )

    @property
    def public_key(self) -> str:
        return self._key.public_key().public_bytes_raw().hex()

    def issue(
        self, pool: str, scope: str, request_id: str, agent: str, cents: int, ttl: float = 30
    ) -> dict:
        if type(ttl) not in (int, float) or not 0 < ttl <= 2**32:
            raise ValueError("Invalid ticket lifetime.")
        payload = {
            "kind": KIND,
            "audience": AUDIENCE,
            "pool": pool,
            "scope": scope,
            "request_id": request_id,
            "agent": agent,
            "cents": cents,
            "expires_at_ms": _now_ms() + math.ceil(1000 * ttl),
        }
        _validate(payload)
        return {"payload": payload, "signature": self._key.sign(canonical(payload)).hex()}


class Exchange:
    def __init__(self, path: Path):
        self._path = Path(path).absolute()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS exchange_pools (
                    pool TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    cap INTEGER NOT NULL CHECK (cap > 0),
                    issuer_key TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0,1))
                ) STRICT
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS exchange_receipts (
                    pool TEXT NOT NULL REFERENCES exchange_pools(pool),
                    request_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    cents INTEGER NOT NULL CHECK (cents > 0),
                    receipt TEXT NOT NULL UNIQUE,
                    PRIMARY KEY (pool, request_id)
                ) STRICT
            """)

    @contextmanager
    def _transaction(self, *, write: bool = True):
        # Never share connection handles across threads or subprocesses.
        with closing(sqlite3.connect(self._path, timeout=30, autocommit=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    @staticmethod
    def _pool(db: sqlite3.Connection, pool: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM exchange_pools WHERE pool=?", (pool,)).fetchone()
        if row is None:
            raise KeyError("Unknown exchange pool.")
        return row

    def register(self, pool: str, manifest: dict, pin: str, issuer_key: str) -> None:
        _identifier(pool)
        key = _hex(issuer_key, 32).hex()
        try:
            raw = canonical(manifest)
            snapshot = json.loads(raw)
            if not verify_manifest(snapshot, _hex(pin, 32).hex()):
                raise ValueError
        except ValueError, TypeError, RecursionError:
            raise ValueError("Invalid signed approval or signing key.") from None
        scope = hashlib.sha256(raw).hexdigest()
        cap = snapshot["payload"]["budget_cents"]
        with self._transaction() as db:
            db.execute(
                """INSERT INTO exchange_pools(pool, scope, cap, issuer_key) VALUES (?,?,?,?)
                   ON CONFLICT(pool) DO NOTHING""",
                (pool, scope, cap, key),
            )
            row = self._pool(db, pool)
            if (row["scope"], row["cap"], row["issuer_key"]) != (scope, cap, key):
                raise RuntimeError("The pool already has a different authorization.")

    def send(self, ticket: dict) -> str:
        if (
            not isinstance(ticket, dict)
            or ticket.keys() != {"payload", "signature"}
            or not isinstance(ticket["payload"], dict)
        ):
            raise ValueError("Invalid exchange ticket.")
        payload = ticket["payload"].copy()
        _validate(payload)
        signature = _hex(ticket["signature"], 64)
        pool, request_id = payload["pool"], payload["request_id"]
        agent, cents = payload["agent"], payload["cents"]
        with self._transaction() as db:
            row = self._pool(db, pool)
            issuer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(row["issuer_key"]))
            try:
                issuer.verify(signature, canonical(payload))
            except InvalidSignature:
                raise ValueError("Invalid delivery signature.") from None
            if payload["scope"] != row["scope"]:
                raise RuntimeError("Approval scope mismatch.")
            if payload["expires_at_ms"] <= _now_ms():
                raise RuntimeError("Delivery ticket expired.")

            # A lost reply never consumes the budget twice. A fresh ticket may
            # recover an existing receipt after revocation without a new effect.
            prior = db.execute(
                "SELECT * FROM exchange_receipts WHERE pool=? AND request_id=?",
                (pool, request_id),
            ).fetchone()
            if prior is not None:
                if (prior["agent"], prior["cents"]) != (agent, cents):
                    raise RuntimeError("Conflicting replay of a delivery request.")
                return prior["receipt"]
            if row["revoked"]:
                raise RuntimeError("Exchange pool revoked.")
            delivered = db.execute(
                "SELECT COALESCE(SUM(cents), 0) FROM exchange_receipts WHERE pool=?", (pool,)
            ).fetchone()[0]
            if cents > row["cap"] - delivered:
                raise RuntimeError("Delivery exceeds the approved budget.")
            receipt = "EX-" + secrets.token_hex(16)
            db.execute(
                "INSERT INTO exchange_receipts VALUES (?,?,?,?,?)",
                (pool, request_id, agent, cents, receipt),
            )
            return receipt

    def revoke(self, pool: str) -> None:
        _identifier(pool)
        with self._transaction() as db:
            self._pool(db, pool)
            db.execute("UPDATE exchange_pools SET revoked=1 WHERE pool=?", (pool,))

    def report(self, pool: str) -> dict:
        _identifier(pool)
        with self._transaction(write=False) as db:
            row = self._pool(db, pool)
            receipts = [
                dict(item)
                for item in db.execute(
                    """SELECT request_id, agent, cents, receipt
                       FROM exchange_receipts WHERE pool=? ORDER BY rowid""",
                    (pool,),
                )
            ]
            return {
                "pool": pool,
                "revoked": bool(row["revoked"]),
                "delivered_cents": sum(item["cents"] for item in receipts),
                "receipts": receipts,
            }
