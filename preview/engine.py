"""One local publisher simulator. No ad network, credentials or real spend."""

import hashlib
import json
import secrets
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from santashield.ad_signer import verify_manifest
from santashield.clearance import Proposal
from santashield.verify import _unique, canonical

from .activation import verify as verify_activation

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent / "examples" / "campaign"
# Cross-checked against the separate NP-042 recording receipt. A bundled demo
# pin demonstrates consistency only. It does not establish a publisher's identity.
DEMO_PIN = "e4436109fee15ff71771ff80c54fc5d6986dbed3b5fc8346800759d9860ca3cf"
MAX_SESSIONS = 64
SETTINGS = (
    "platform",
    "market",
    "destination",
    "ad_account",
    "budget_cents",
    "currency",
    "evaluation_id",
)
EDITABLE = frozenset(("copy", "market", "destination", "ad_account", "budget_cents"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


class Engine:
    def __init__(self):
        self.require_activation = False
        # Fix the trust anchor and verified bytes for the lifetime of this instance.
        signed = _read_json(HERE / "manifest.json")
        if not verify_manifest(signed, DEMO_PIN):
            raise ValueError("Invalid demo signature or signing key.")
        payload = signed["payload"]
        launch = _read_json(SAMPLE / "launch.json")
        approval = _read_json(SAMPLE / "clearance.json")
        image = (SAMPLE / "creative.png").read_bytes()
        copy = (SAMPLE / "copy.txt").read_bytes()
        if (
            canonical(launch) != canonical({k: payload[k] for k in SETTINGS})
            or canonical(approval["data"] | approval["approval"])
            != canonical({k: v for k, v in payload.items() if k not in {"kind", "signed_at"}})
            or _sha(image) != payload["creative_sha256"]
            or _sha(copy) != payload["copy_sha256"]
        ):
            raise ValueError("The example files differ from the signed clearance.")
        self._manifest = canonical(signed)
        self._approved = {
            **launch,
            "creative_sha256": payload["creative_sha256"],
            "copy_sha256": payload["copy_sha256"],
            "copy": copy.decode("utf-8"),
        }
        self._lock = threading.Lock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        # Share one immutable image across sessions. A publisher-side replacement
        # uses that row's private creative override and never changes the approval.
        self._db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE asset(id INTEGER PRIMARY KEY, image BLOB NOT NULL) STRICT;
            CREATE TABLE publisher(
                session_id TEXT PRIMARY KEY, publisher_id TEXT NOT NULL UNIQUE,
                creative BLOB, copy TEXT NOT NULL, platform TEXT NOT NULL, market TEXT NOT NULL,
                destination TEXT NOT NULL, ad_account TEXT NOT NULL, budget_cents INTEGER NOT NULL,
                currency TEXT NOT NULL, evaluation_id TEXT NOT NULL, active INTEGER NOT NULL,
                activation BLOB
            ) STRICT;
            CREATE TABLE events(
                session_id TEXT REFERENCES publisher(session_id) ON DELETE CASCADE,
                revision INTEGER, event TEXT NOT NULL, PRIMARY KEY(session_id, revision)
            ) STRICT;
        """)
        with self._db:
            self._db.execute("INSERT INTO asset VALUES (1, ?)", (image,))

    def close(self):
        with self._lock:
            self._db.close()

    def start(self) -> dict:
        session = secrets.token_hex(16)
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM publisher WHERE rowid IN "
                "(SELECT rowid FROM publisher ORDER BY rowid DESC LIMIT -1 OFFSET ?)",
                (MAX_SESSIONS - 1,),
            )
            self._db.execute(
                """INSERT INTO publisher VALUES (
                    :session_id, :publisher_id, NULL, :copy, :platform, :market, :destination,
                    :ad_account, :budget_cents, :currency, :evaluation_id, 0, NULL
                )""",
                self._approved
                | {
                    "session_id": session,
                    "publisher_id": "SIM-" + secrets.token_hex(6),
                    "budget_cents": 5_000_000,
                },
            )
            return self._state(session, "start")

    def read(self, session: str) -> dict:
        with self._lock, self._db:
            return self._state(session)

    def _state(self, session: str, action: str | None = None) -> dict:
        row = self._db.execute(
            """SELECT p.*, COALESCE(p.creative, a.image) AS image
               FROM publisher p JOIN asset a ON a.id=1 WHERE p.session_id=?""",
            (session,),
        ).fetchone()
        if row is None:
            raise KeyError("Unknown demo session.")
        current = {key: row[key] for key in SETTINGS}
        current.update(
            copy=row["copy"],
            copy_sha256=_sha(row["copy"].encode()),
            creative_sha256=_sha(row["image"]),
        )
        changes = []
        for key in (*SETTINGS, "creative_sha256", "copy_sha256"):
            if current[key] != self._approved[key]:
                field = "copy" if key == "copy_sha256" else key
                changes.append(
                    {"field": field, "approved": self._approved[field], "current": current[field]}
                )

        events = [
            json.loads(entry[0])
            for entry in self._db.execute(
                "SELECT event FROM events WHERE session_id=? ORDER BY revision", (session,)
            )
        ]
        active = bool(row["active"])
        if action is None and (
            events[-1]["changes"] != changes or (events[-1]["status"] == "active") != active
        ):
            action = "drift"
        if active and (changes or action == "drift"):
            self._db.execute(
                "UPDATE publisher SET active=0, activation=NULL WHERE session_id=?", (session,)
            )
            active = False
        status = "paused" if changes else "active" if active else "ready"
        if action:
            detail = {
                "start": "Read back a $50,000 budget against the signed $5,000 limit.",
                "restore": "Restored the approved files and settings.",
                "edit": "Read back the publisher edit.",
                "activate": "Verified the saved version again before simulated activation.",
                "drift": "Detected a change outside this review.",
            }[action]
            if status == "paused":
                detail += " Simulation paused."
            elif status == "ready":
                detail += " Awaiting activation."
            event = {
                "revision": len(events) + 1,
                "action": action,
                "status": status,
                "changed_fields": [change["field"] for change in changes],
                "changes": changes,
                "detail": detail,
                "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
            }
            self._db.execute(
                "INSERT INTO events VALUES (?,?,?)", (session, event["revision"], json.dumps(event))
            )
            events.append(event)
        state = {
            "session_id": session,
            "publisher_id": row["publisher_id"],
            "revision": len(events),
            "status": status,
            "matched": not changes,
            "signature_valid": True,
            "manifest": json.loads(self._manifest),
            "approved": self._approved.copy(),
            "current": current,
            "changes": changes,
            "events": events,
        }
        if active and row["activation"] is not None:
            state["activation"] = json.loads(row["activation"])
        return state

    def _edit(self, session: str, values: dict | None):
        if not isinstance(values, dict) or not values or not values.keys() <= EDITABLE:
            raise ValueError("Edit at least one supported field.")
        changes = dict(values)
        base = {
            k: v for k, v in self._approved.items() if k not in {"copy_sha256", "evaluation_id"}
        }
        checked = Proposal.model_validate(base | changes)
        if checked.budget_cents > 100_000_000 or not checked.copy.strip():
            raise ValueError("Use a nonempty ad and a budget up to $1,000,000.")
        # Only fixed, allowlisted column names can reach this SQL. Values are bound.
        fields = ", ".join(f"{key}=?" for key in changes)
        self._db.execute(
            f"UPDATE publisher SET {fields}, active=0, activation=NULL WHERE session_id=?",
            (*changes.values(), session),
        )

    def act(
        self,
        session: str,
        revision: int,
        action: str,
        values: dict | None = None,
        *,
        authorization: tuple[dict, str] | None = None,
    ) -> dict:
        with self._lock:
            # Persist a detected pause even if the requested transition is now stale.
            with self._db:
                before = self._state(session)
            if type(revision) is not int or revision != before["revision"]:
                raise RuntimeError("Stale publisher revision. Refresh the demo.")
            if action != "edit" and values is not None:
                raise ValueError("Only edits accept values.")
            with self._db:
                if action == "activate":
                    if before["status"] != "ready":
                        raise RuntimeError("Only an exact, inactive match can be activated.")
                    if self.require_activation and authorization is None:
                        raise RuntimeError("Missing activation authorization.")
                    record = None
                    if authorization is not None:
                        # Recheck after the vault call under the same lock as the transition.
                        receipt, key = authorization
                        record = canonical(receipt)
                        frozen = json.loads(record)
                        if (
                            not verify_activation(frozen, signer_key=key, approval_key=DEMO_PIN)
                            or frozen["payload"]["publisher_id"] != before["publisher_id"]
                            or frozen["payload"]["revision"] != revision
                            or canonical(frozen["manifest"]) != self._manifest
                        ):
                            raise RuntimeError("Activation authorization mismatch.")
                    self._db.execute(
                        "UPDATE publisher SET active=1, activation=? WHERE session_id=?",
                        (record, session),
                    )
                elif action == "restore":
                    self._db.execute(
                        """UPDATE publisher SET creative=NULL, copy=:copy, platform=:platform,
                           market=:market, destination=:destination, ad_account=:ad_account,
                           budget_cents=:budget_cents, currency=:currency, evaluation_id=:evaluation_id,
                           active=0, activation=NULL WHERE session_id=:session_id""",
                        self._approved | {"session_id": session},
                    )
                elif action == "edit":
                    self._edit(session, values)
                else:
                    raise RuntimeError("Unknown demo action.")
                return self._state(session, action)
