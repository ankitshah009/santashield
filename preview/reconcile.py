"""Compare controller reservations with independent, simulated delivery receipts.

This is an audit, never a retry or refund. A matching delivery under lease may
be awaiting acknowledgement. Keep the amount reserved until it is settled.
The CLI reads idle, checkpointed databases without creating SQLite sidecars.
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from .ledger import _snapshot

_PENDING = {"awaiting_delivery", "unacknowledged_delivery"}


def compare(snapshot: dict, report: dict) -> dict:
    """Use exact integer cents. Positive difference means delivery exceeds booked spend."""
    orders, deliveries = snapshot["orders"], report["receipts"]
    cap, committed = snapshot["cap_cents"], snapshot["committed_cents"]
    reserved, available = snapshot["reserved_cents"], snapshot["available_cents"]
    delivered = report["delivered_cents"]
    exceptions = []

    def flag(code, request_id=None, ledger_cents=None, exchange_cents=None):
        exceptions.append(
            {
                "code": code,
                "request_id": request_id,
                "ledger_cents": ledger_cents,
                "exchange_cents": exchange_cents,
            }
        )

    if any(type(n) is not int for n in (cap, committed, reserved, available, delivered)):
        raise ValueError("Expected integer totals in cents.")
    if type(snapshot["revoked"]) is not bool or type(report["revoked"]) is not bool:
        raise ValueError("Expected Boolean revocation flags.")
    if snapshot["pool"] != report["pool"]:
        flag("pool_mismatch")
    if snapshot["revoked"] is not report["revoked"]:
        flag("revoked_mismatch")
    if "scope" in report and report["scope"] != snapshot["scope"]:
        flag("scope_mismatch")
    if "cap_cents" in report and (
        type(report["cap_cents"]) is not int or report["cap_cents"] != cap
    ):
        flag("cap_mismatch", None, cap, report["cap_cents"])

    def index(rows, *, controller):
        result = {}
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Expected an array of records.")
        receipts = Counter(row["receipt"] for row in rows if row.get("receipt"))
        for row in rows:
            key, cents = row["request_id"], row["cents"]
            if not all(isinstance(v, str) and v.strip() for v in (key, row["agent"])):
                raise ValueError("Invalid order or receipt identity.")
            if type(cents) is not int or cents <= 0:
                raise ValueError("Expected positive integer amounts in cents.")
            amounts = (cents, None) if controller else (None, cents)
            if key in result:
                flag("duplicate_order" if controller else "duplicate_delivery", key, *amounts)
            if row.get("receipt") and receipts[row["receipt"]] > 1:
                flag("duplicate_receipt", key, *amounts)
            result[key] = row
        return result

    local = index(orders, controller=True)
    external = index(deliveries, controller=False)
    unacknowledged = 0
    for key in sorted(local.keys() | external.keys()):
        order, receipt = local.get(key), external.get(key)
        left = order["cents"] if order else 0
        right = receipt["cents"] if receipt else 0
        if not order:
            flag("unknown_delivery", key, left, right)
            continue
        status = order["status"]
        if status not in {"committed", "reserved", "leased", "denied"}:
            flag("invalid_order", key, left, right)
        elif status != "committed" and order.get("receipt") is not None:
            flag("unexpected_receipt", key, left, right)
        if not receipt:
            if status == "committed":
                flag("missing_receipt", key, left, right)
            elif status in {"reserved", "leased"}:
                flag("awaiting_delivery", key, left, right)
        elif status in {"denied", "reserved"}:
            flag("unauthorized_delivery", key, left, right)
        elif not isinstance(receipt.get("receipt"), str) or not receipt["receipt"].strip():
            flag("missing_receipt", key, left, right)
        elif order["agent"] != receipt["agent"] or left != right:
            flag("delivery_mismatch", key, left, right)
        elif status == "committed" and order.get("receipt") != receipt["receipt"]:
            flag("receipt_mismatch", key, left, right)
        elif status == "leased":
            flag("unacknowledged_delivery", key, left, right)
            unacknowledged += right

    booked = sum(row["cents"] for row in orders if row["status"] == "committed")
    held = sum(row["cents"] for row in orders if row["status"] in {"reserved", "leased"})
    sent = sum(row["cents"] for row in deliveries)
    if (booked, held, cap - booked - held) != (committed, reserved, available):
        flag("ledger_totals_mismatch", None, committed + reserved, sent)
    if sent != delivered:
        flag("exchange_total_mismatch", None, committed, delivered)
    if cap <= 0 or max(sent, delivered, booked + held, committed + reserved) > cap:
        flag("cap_exceeded", None, booked + held, sent)

    status = "pending" if exceptions else "balanced"
    if any(item["code"] not in _PENDING for item in exceptions):
        status = "diverged"
    return {
        "pool": snapshot["pool"],
        "status": status,
        "cap_cents": cap,
        "committed_cents": committed,
        "reserved_cents": reserved,
        "available_cents": available,
        "delivered_cents": delivered,
        "unacknowledged_cents": unacknowledged,
        "difference_cents": delivered - committed,
        "exceptions": exceptions,
    }


def _stamp(path: Path) -> tuple:
    # SQLite's immutable reader can skip a live WAL. Refuse incomplete snapshots.
    for suffix in ("-wal", "-journal"):
        sibling = path.with_name(path.name + suffix)
        if sibling.exists() and sibling.stat().st_size:
            raise ValueError("Uncheckpointed database.")
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def read(pool: str, root: Path) -> dict:
    ledger, exchange = (root.absolute() / name for name in ("ledger.sqlite3", "exchange.sqlite3"))
    before = (_stamp(ledger), _stamp(exchange))
    if before[0][:2] == before[1][:2]:
        raise ValueError("Expected separate stores.")
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        snapshot = _snapshot(db, pool)
    with closing(sqlite3.connect(exchange.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        info = db.execute(
            "SELECT scope, cap, revoked FROM exchange_pools WHERE pool=?", (pool,)
        ).fetchone()
        if info is None:
            raise KeyError("Unknown exchange pool.")
        receipts = [
            dict(row)
            for row in db.execute(
                "SELECT request_id, agent, cents, receipt FROM exchange_receipts WHERE pool=?",
                (pool,),
            )
        ]
    if before != (_stamp(ledger), _stamp(exchange)):
        raise ValueError("Concurrent change.")
    return compare(
        snapshot,
        {
            "pool": pool,
            "scope": info["scope"],
            "cap_cents": info["cap"],
            "revoked": bool(info["revoked"]),
            "receipts": receipts,
            "delivered_cents": sum(row["cents"] for row in receipts),
        },
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("pool")
    parser.add_argument("--root", type=Path, default=Path(".local/budget"))
    args = parser.parse_args(argv)
    try:
        result = read(args.pool, args.root)
    except OSError, sqlite3.Error, KeyError, ValueError, TypeError:
        print(
            "Cannot reconcile. Check the pool and retry when both stores are idle.", file=sys.stderr
        )
        return 2
    print(json.dumps(result, indent=2))
    return int(result["status"] == "diverged")


if __name__ == "__main__":
    raise SystemExit(main())
