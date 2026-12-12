"""Compare independently persisted controller and exchange records."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from preview.engine import DEMO_PIN
from preview.exchange import Exchange, Issuer
from preview.ledger import Ledger
from preview.reconcile import compare, main, read

POOL = "holiday-1"
AGENT = "Display East"
AMOUNT = 130_013
MANIFEST = json.loads((Path(__file__).resolve().parents[1] / "preview/manifest.json").read_bytes())


@pytest.fixture
def stores(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    snapshot = ledger.open(POOL, MANIFEST, DEMO_PIN)
    exchange = Exchange(tmp_path / "exchange.sqlite3")
    issuer = Issuer()
    exchange.register(POOL, MANIFEST, DEMO_PIN, issuer.public_key)
    ticket = issuer.issue(POOL, snapshot["scope"], "A", AGENT, AMOUNT)
    return ledger, exchange, ticket


@pytest.fixture
def settled(stores):
    ledger, exchange, ticket = stores
    ledger.reserve(POOL, "A", AGENT, AMOUNT)
    lease = ledger.take(POOL, "buyer")
    ledger.settle(POOL, "A", lease["token"], exchange.send(ticket))
    return ledger.snapshot(POOL), exchange.report(POOL)


def codes(result):
    return {row["code"] for row in result["exceptions"]}


def test_unacknowledged_delivery_can_be_reconciled_without_another_effect(stores, tmp_path):
    ledger, exchange, ticket = stores
    assert read(POOL, tmp_path)["status"] == "balanced"
    ledger.reserve(POOL, "A", AGENT, AMOUNT)
    ledger.reserve(POOL, "B", AGENT, 500_000)  # Denied, with no exchange effect.
    assert codes(read(POOL, tmp_path)) == {"awaiting_delivery"}
    lease = ledger.take(POOL, "buyer")
    receipt = exchange.send(ticket)
    pending = read(POOL, tmp_path)
    assert pending["status"] == "pending"
    assert pending["exceptions"] == [
        {
            "code": "unacknowledged_delivery",
            "request_id": "A",
            "ledger_cents": AMOUNT,
            "exchange_cents": AMOUNT,
        }
    ]
    assert pending["difference_cents"] == pending["unacknowledged_cents"] == AMOUNT
    assert pending["reserved_cents"] == AMOUNT
    assert pending["available_cents"] == 500_000 - AMOUNT
    assert exchange.send(ticket) == receipt
    ledger.settle(POOL, "A", lease["token"], receipt)
    result = read(POOL, tmp_path)
    assert result["status"] == "balanced" and not result["exceptions"]
    assert result["committed_cents"] == result["delivered_cents"] == AMOUNT
    assert result["difference_cents"] == result["unacknowledged_cents"] == 0


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("pool", "other", "pool_mismatch"),
        ("revoked", True, "revoked_mismatch"),
        ("scope", "0" * 64, "scope_mismatch"),
        ("cap_cents", 499_999, "cap_mismatch"),
        ("delivered_cents", AMOUNT + 1, "exchange_total_mismatch"),
        ("delivered_cents", 500_001, "cap_exceeded"),
    ],
)
def test_independent_totals_and_pool_bindings(settled, key, value, code):
    snapshot, report = settled
    result = compare(snapshot, report | {key: value})
    assert result["status"] == "diverged" and code in codes(result)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"agent": "Another buyer"}, "delivery_mismatch"),
        ({"receipt": "other"}, "receipt_mismatch"),
        ({"receipt": ""}, "missing_receipt"),
        ({"cents": AMOUNT + 1}, "delivery_mismatch"),
        ({"request_id": "other"}, "unknown_delivery"),
    ],
)
def test_receipt_divergence_including_equal_totals(settled, changes, code):
    snapshot, report = settled
    report["receipts"][0].update(changes)
    result = compare(snapshot, report)
    assert result["status"] == "diverged" and code in codes(result)
    if "request_id" in changes:
        assert "missing_receipt" in codes(result)
    if "cents" in changes:
        assert result["exceptions"][0]["exchange_cents"] == AMOUNT + 1


def test_duplicates_and_inconsistent_counters(settled):
    snapshot, report = settled
    report["receipts"] *= 2
    snapshot["orders"] *= 2
    result = compare(snapshot, report)
    assert result["status"] == "diverged"
    assert codes(result) == {
        "duplicate_order",
        "duplicate_receipt",
        "duplicate_delivery",
        "exchange_total_mismatch",
        "ledger_totals_mismatch",
    }


def test_delivery_never_authorized_by_denied_or_unleased_orders(stores):
    ledger, exchange, ticket = stores
    exchange.send(ticket)
    assert codes(compare(ledger.snapshot(POOL), exchange.report(POOL))) == {"unknown_delivery"}
    ledger.reserve(POOL, "A", AGENT, AMOUNT)
    assert codes(compare(ledger.snapshot(POOL), exchange.report(POOL))) == {"unauthorized_delivery"}
    state = ledger.snapshot(POOL)
    state["orders"][0]["status"] = "denied"
    assert "unauthorized_delivery" in codes(compare(state, exchange.report(POOL)))


def test_reject_invalid_amounts(settled):
    snapshot, report = settled
    with pytest.raises(ValueError):
        compare(snapshot | {"reserved_cents": False}, report)
    report["receipts"][0]["cents"] = float(AMOUNT)
    with pytest.raises(ValueError):
        compare(snapshot, report)


def test_invalid_rows_cannot_reconcile_as_balanced(settled):
    snapshot, report = settled
    for bad in ({"revoked": 0}, {"receipts": [None]}, {"receipts": {}}):
        with pytest.raises(ValueError):
            compare(snapshot, report | bad)


def files(root):
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.iterdir()}


def test_cli_is_read_only_and_detects_scope_and_cap_changes(settled, tmp_path, capsys):
    args = [POOL, "--root", str(tmp_path)]
    before = files(tmp_path)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == compare(*settled)
    assert files(tmp_path) == before
    with closing(sqlite3.connect(tmp_path / "exchange.sqlite3")) as db, db:
        db.execute("UPDATE exchange_pools SET scope='other', cap=cap+1, revoked=1")
    before = files(tmp_path)
    assert main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert codes(result) == {"scope_mismatch", "cap_mismatch", "revoked_mismatch"}
    assert files(tmp_path) == before


def test_cli_missing_databases_and_uncheckpointed_writer(stores, tmp_path, capsys):
    bad = tmp_path / "missing"
    assert main([POOL, "--root", str(bad)]) == 2 and not bad.exists()
    assert main(["other", "--root", str(tmp_path)]) == 2
    with closing(sqlite3.connect(tmp_path / "ledger.sqlite3")) as db:
        with db:
            db.execute("UPDATE budget_pools SET revoked=1")
        # The WAL contains a newer snapshot than the immutable main file.
        assert main([POOL, "--root", str(tmp_path)]) == 2
    assert not capsys.readouterr().out
    assert main([POOL, "--root", str(tmp_path)]) == 1
