"""The local agent can release only outstanding orders in the workshop ledger."""

import hashlib
import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .models import Case, Order
from .policy import evaluate
from .providers import ProviderError, Providers
from .verify import canonical, verify_receipt
from .workshop import SHIPMENTS


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class MissingRecord(Exception):
    pass


class Workshop:
    def __init__(self, db: Path, providers: Providers):
        self.db = db
        self.providers = providers
        db.parent.mkdir(exist_ok=True, parents=True)
        with self.transaction() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, started TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY, session_id TEXT REFERENCES sessions(id),
                    case_id TEXT NOT NULL, created TEXT NOT NULL, parent INTEGER,
                    verdict TEXT NOT NULL, attempted INTEGER NOT NULL, outcome TEXT NOT NULL,
                    checks TEXT NOT NULL, analyst TEXT NOT NULL, vault TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS session_events ON events(session_id, id);
                CREATE TABLE IF NOT EXISTS releases(
                    session_id TEXT REFERENCES sessions(id), shipment TEXT NOT NULL,
                    receipt TEXT NOT NULL, PRIMARY KEY(session_id, shipment)
                );
            """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.db, timeout=30)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def start(self):
        session = secrets.token_hex(16)
        with self.transaction() as conn:
            conn.execute("INSERT INTO sessions VALUES (?, ?)", (session, now()))
        return session

    def history(self, session: str):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            if not conn.execute("SELECT 1 FROM sessions WHERE id=?", (session,)).fetchone():
                raise MissingRecord
            rows = conn.execute(
                "SELECT * FROM events WHERE session_id=? ORDER BY id DESC", (session,)
            )
            events = [dict(row) for row in rows]
            for event in events:
                event["checks"] = json.loads(event["checks"])
            receipts = [
                json.loads(row[0])
                for row in conn.execute(
                    "SELECT receipt FROM releases WHERE session_id=?", (session,)
                )
            ]
            return {"events": events, "receipts": receipts}

    def rescue(self, session: str, parent: int):
        # Never repair an untrusted message in place or reuse its sender/destination.
        with closing(sqlite3.connect(self.db)) as conn:
            row = conn.execute(
                "SELECT case_id FROM events WHERE id=? AND session_id=? "
                "AND parent IS NULL AND verdict='block'",
                (parent, session),
            ).fetchone()
        if not row:
            raise MissingRecord
        return self.review(session, row[0], SHIPMENTS[row[0]].manifest, parent=parent)

    def review(self, session: str, case_id: Case, incoming: Order, *, parent: int | None = None):
        item = SHIPMENTS[case_id]
        with closing(sqlite3.connect(self.db)) as conn:
            if not conn.execute("SELECT 1 FROM sessions WHERE id=?", (session,)).fetchone():
                raise MissingRecord
        try:
            assessment = self.providers.analyze(incoming.message)
        except ProviderError:
            assessment = None
        decision = evaluate(incoming, item.manifest, assessment)
        checks = [asdict(c) for c in decision.checks]
        verdict = decision.verdict
        outcome = {"allow": "released", "block": "blocked", "hold": "held"}[verdict]
        attempted = False
        receipt = None
        # Serialize check + signing + insertion, including concurrent double clicks.
        with self.transaction() as conn:
            if verdict == "allow":
                prior = conn.execute(
                    "SELECT receipt FROM releases WHERE session_id=? AND shipment=?",
                    (session, item.number),
                ).fetchone()
                if prior:
                    receipt = json.loads(prior["receipt"])
                    outcome = "duplicate"
                else:
                    attempted = True
                    payload = {
                        "session_id": hashlib.sha256(session.encode()).hexdigest(),
                        "shipment": item.number,
                        "signed_at": now(),
                        **item.manifest.model_dump(
                            include={"supplier", "account", "quantity", "amount_cents"}
                        ),
                    }
                    try:
                        signature = self.providers.sign(canonical(payload))
                        key = self.providers.public_key
                        receipt = {"payload": payload, "signature": signature, "public_key": key}
                        if not verify_receipt(receipt, key):
                            raise ProviderError("Signature verification failed")
                    except ProviderError:
                        receipt = None
                        verdict = "hold"
                        outcome = "signing_failed"
                        checks.append(
                            {
                                "code": "signature",
                                "label": "Signature",
                                "status": "hold",
                                "detail": "Signing or verification failed. No toys released.",
                            }
                        )
                    else:
                        conn.execute(
                            "INSERT INTO releases VALUES (?,?,?)",
                            (session, item.number, json.dumps(receipt)),
                        )
            event_id = conn.execute(
                "INSERT INTO events(session_id,case_id,created,parent,verdict,attempted,outcome,"
                "checks,analyst,vault) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    session,
                    case_id,
                    now(),
                    parent,
                    verdict,
                    attempted,
                    outcome,
                    json.dumps(checks),
                    self.providers.analyst,
                    self.providers.vault,
                ),
            ).lastrowid

        return {
            "id": event_id,
            "case_id": case_id,
            "parent": parent,
            "verdict": verdict,
            "rules_only": decision.rules_only,
            "outcome": outcome,
            "checks": checks,
            "attempted": attempted,
            "assessment": None
            if assessment is None
            else {
                "risk": assessment.risk,
                "reason": assessment.reason,
                "evidence": assessment.evidence,
            },
            "receipt": receipt,
            "can_rescue": verdict == "block" and parent is None,
            **self.history(session),
        }
