"""Local SQLite integration checks. No live signing, network or timing sleeps."""

import hashlib
import json
import multiprocessing
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import ledger
from preview.engine import DEMO_PIN, HERE
from preview.ledger import Ledger
from santashield.verify import canonical

POOL = "Evergreen session 1"
AGENT = "Holiday buyer"
CAP = 500_000
ORDER_KEYS = {"request_id", "agent", "cents", "status", "reason", "attempts", "receipt"}


@pytest.fixture
def manifest():
    return json.loads((HERE / "manifest.json").read_bytes())


@pytest.fixture
def store(tmp_path, manifest):
    result = Ledger(tmp_path / "budget.sqlite3")
    result.open(POOL, manifest, DEMO_PIN)
    return result


def _sign(manifest, **changes):
    key = Ed25519PrivateKey.generate()
    payload = manifest["payload"] | changes
    return {
        "payload": payload,
        "public_key": key.public_key().public_bytes_raw().hex(),
        "signature": key.sign(canonical(payload)).hex(),
    }


def test_signed_scope_is_durable_and_reopening_cannot_refill(store, manifest):
    assert store.snapshot(POOL) == {
        "pool": POOL,
        "scope": hashlib.sha256(canonical(manifest)).hexdigest(),
        "cap_cents": CAP,
        "reserved_cents": 0,
        "committed_cents": 0,
        "available_cents": CAP,
        "revoked": False,
        "orders": [],
    }
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    store.reserve(POOL, "flight 1", AGENT, CAP)
    current = store.snapshot(POOL)
    assert Ledger(store.path).open(POOL, manifest, DEMO_PIN) == current
    replacement = _sign(manifest, budget_cents=CAP * 2)
    with pytest.raises(RuntimeError):
        store.open(POOL, replacement, replacement["public_key"])
    assert store.snapshot(POOL) == current
    assert store.open("Separate simulation", manifest, DEMO_PIN)["available_cents"] == CAP


def test_invalid_or_unpinned_approvals_cannot_allocate(tmp_path, manifest):
    book = Ledger(tmp_path / "new.db")
    blocked = _sign(manifest, verdict="block")
    modified = manifest | {"payload": manifest["payload"] | {"budget_cents": CAP + 1}}
    for data, key in (
        (manifest, None),
        (manifest, ""),
        (manifest, "0" * 64),
        (modified, DEMO_PIN),
        (blocked, blocked["public_key"]),
        (None, DEMO_PIN),
        ({"payload": object()}, DEMO_PIN),
    ):
        with pytest.raises(ValueError):
            book.open(POOL, data, key)
    with pytest.raises(KeyError):
        book.snapshot(POOL)


def test_exact_cap_denial_retries_and_request_collisions(store):
    first = store.reserve(POOL, "placement A", AGENT, CAP - 1)
    assert first == {
        "request_id": "placement A",
        "agent": AGENT,
        "cents": CAP - 1,
        "status": "reserved",
        "reason": "",
        "attempts": 0,
        "receipt": None,
    }
    denied = store.reserve(POOL, "placement B", AGENT, 2)
    assert denied["status"] == "denied" and denied["reason"] == "budget_exceeded"
    assert store.reserve(POOL, "placement C", AGENT, 1)["status"] == "reserved"
    reopened = Ledger(store.path)
    assert reopened.reserve(POOL, "placement A", AGENT, CAP - 1) == first
    assert reopened.reserve(POOL, "placement B", AGENT, 2) == denied
    for request_id, agent, cents in (
        ("placement A", "Other agent", CAP - 1),
        ("placement A", AGENT, 1),
        ("placement B", AGENT, 1),
    ):
        with pytest.raises(RuntimeError):
            reopened.reserve(POOL, request_id, agent, cents)
    assert reopened.take(POOL, "worker 1")["request_id"] == "placement A"
    assert reopened.take(POOL, "worker 2")["request_id"] == "placement C"
    assert reopened.take(POOL, "worker 3") is None
    snapshot = reopened.snapshot(POOL)
    assert len(snapshot["orders"]) == 3
    assert snapshot["reserved_cents"] == CAP and snapshot["available_cents"] == 0


def test_fencing_expiration_reclaim_and_settlement(store, monkeypatch):
    now = 1_800_000_000_000_000_000
    monkeypatch.setattr(ledger, "time_ns", lambda: now)
    store.reserve(POOL, "one", AGENT, 123)
    store.reserve(POOL, "two", AGENT, 70)
    first = store.take(POOL, "worker A", ttl=0.25)
    assert first.keys() == ORDER_KEYS | {"token"}
    assert first["attempts"] == 1 and first["status"] == "leased"
    second = store.take(POOL, "worker B")
    assert first["token"] != second["token"]
    with pytest.raises(RuntimeError):
        store.settle(POOL, "one", second["token"], "wrong order")
    now += 250_000_000
    with pytest.raises(RuntimeError):
        store.settle(POOL, "one", first["token"], "arrived too late")
    recovered = Ledger(store.path).take(POOL, "worker C")
    assert recovered["request_id"] == "one" and recovered["attempts"] == 2
    assert recovered["token"] != first["token"]
    assert store.take(POOL, "worker D") is None
    with pytest.raises(RuntimeError):
        store.settle(POOL, "one", first["token"], "superseded")
    replay = store.reserve(POOL, "one", AGENT, 123)
    assert replay.keys() == ORDER_KEYS and replay["status"] == "leased"
    assert store.settle(POOL, "one", recovered["token"], "receipt: abc") is None
    with pytest.raises(RuntimeError):
        store.settle(POOL, "one", recovered["token"], "receipt: changed")
    committed = store.reserve(POOL, "one", AGENT, 123)
    assert committed["status"] == "committed" and committed["receipt"] == "receipt: abc"
    snapshot = Ledger(store.path).snapshot(POOL)
    assert all(order.keys() == ORDER_KEYS for order in snapshot["orders"])
    assert snapshot["reserved_cents"] == 70
    assert snapshot["committed_cents"] == 123
    assert snapshot["available_cents"] == CAP - 193
    assert store.reserve(POOL, "three", AGENT, CAP - 192)["status"] == "denied"


def test_revocation_preserves_uncertain_deliveries_and_accepts_inflight_receipt(
    store, manifest, monkeypatch
):
    now = 1_800_000_000_000_000_000
    monkeypatch.setattr(ledger, "time_ns", lambda: now)
    for request in ("confirmed", "uncertain", "queued"):
        store.reserve(POOL, request, AGENT, 10)
    on_time = store.take(POOL, "fast")
    late = store.take(POOL, "slow")
    revoked = store.revoke(POOL)
    assert revoked["revoked"] and revoked["reserved_cents"] == 30
    assert store.open(POOL, manifest, DEMO_PIN) == revoked
    assert store.revoke(POOL) == revoked
    denied = store.reserve(POOL, "next", AGENT, 1)
    assert denied["status"] == "denied" and denied["reason"] == "revoked"
    assert store.reserve(POOL, "queued", AGENT, 10)["status"] == "reserved"
    assert store.take(POOL, "retry") is None
    store.settle(POOL, "confirmed", on_time["token"], "receipt")
    now += 6_000_000_000
    assert store.take(POOL, "retry") is None
    with pytest.raises(RuntimeError):
        store.settle(POOL, "uncertain", late["token"], "late")
    snapshot = Ledger(store.path).snapshot(POOL)
    assert snapshot["reserved_cents"] == 20 and snapshot["committed_cents"] == 10
    assert [o["status"] for o in snapshot["orders"]] == [
        "committed",
        "leased",
        "reserved",
        "denied",
    ]


def _contend(path, gate, request_id, manifest):
    gate.wait(timeout=20)
    book = Ledger(path)
    book.open(POOL, manifest, DEMO_PIN)
    gate.wait(timeout=20)
    order = book.reserve(POOL, request_id, AGENT, CAP)
    if order["status"] == "reserved":
        assert book.take(POOL, "interrupted", ttl=60) is not None
        os._exit(17)  # Simulated abrupt exit before recording any publisher receipt.


def test_independent_processes_race_to_open_and_exhaust_one_cap(tmp_path, manifest, monkeypatch):
    path = tmp_path / "workers.db"
    context = multiprocessing.get_context("spawn")
    gate = context.Barrier(2)
    workers = [
        context.Process(target=_contend, args=(path, gate, name, manifest))
        for name in ("placement A", "placement B")
    ]
    for worker in workers:
        worker.start()
    try:
        for worker in workers:
            worker.join(timeout=30)
            assert not worker.is_alive()
        assert sorted(worker.exitcode for worker in workers) == [0, 17]
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
            worker.close()
    recovered = Ledger(path)
    snapshot = recovered.snapshot(POOL)
    assert snapshot["reserved_cents"] == CAP and snapshot["available_cents"] == 0
    assert [order["status"] for order in snapshot["orders"]] == ["leased", "denied"]
    assert recovered.reserve(POOL, "more", AGENT, 1)["status"] == "denied"
    future = ledger.time_ns() + 61_000_000_000
    monkeypatch.setattr(ledger, "time_ns", lambda: future)
    retry = recovered.take(POOL, "replacement")
    assert retry["attempts"] == 2
    recovered.settle(POOL, retry["request_id"], retry["token"], "deduplicated receipt")
    assert recovered.snapshot(POOL)["committed_cents"] == CAP


def test_racing_identical_orders_claims_and_duplicate_settlements(store):
    gate = Barrier(4)

    def contender(index):
        gate.wait(timeout=10)
        store.reserve(POOL, "shared", AGENT, 70)
        gate.wait(timeout=10)
        return store.take(POOL, str(index), ttl=60)

    with ThreadPoolExecutor(max_workers=4) as executor:
        won = [order for order in executor.map(contender, range(4)) if order]
        assert len(won) == 1
        assert store.snapshot(POOL)["reserved_cents"] == 70

        def report(index):
            gate.wait(timeout=10)
            try:
                store.settle(POOL, "shared", won[0]["token"], str(index))
                return str(index)
            except RuntimeError:
                return None

        results = [value for value in executor.map(report, range(4)) if value is not None]
    snapshot = store.snapshot(POOL)
    assert results == [snapshot["orders"][0]["receipt"]]
    assert snapshot["committed_cents"] == 70 and snapshot["reserved_cents"] == 0


@pytest.mark.parametrize("cents", [0, -1, 0.25, True, "12", 2**53, None])
def test_reject_unsafe_cents(store, cents):
    with pytest.raises(ValueError):
        store.reserve(POOL, "one", AGENT, cents)
    assert not store.snapshot(POOL)["orders"]


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan"), True, "1", 10**400])
def test_reject_bad_lease_duration(store, duration):
    with pytest.raises(ValueError):
        store.take(POOL, "test", duration)


@pytest.mark.parametrize("value", [None, 3, "", " ", " agent", "bad\nname", "x" * 129])
def test_reject_bad_identifiers(store, value):
    with pytest.raises(ValueError):
        store.reserve(POOL, value, AGENT, 1)
    with pytest.raises(ValueError):
        store.reserve(POOL, "task", value, 1)
    with pytest.raises(ValueError):
        store.take(POOL, value)
    with pytest.raises(ValueError):
        store.snapshot(value)


def test_invalid_receipt_leaves_lease_intact(store):
    store.reserve(POOL, "req", AGENT, 123)
    token = store.take(POOL, "worker")["token"]
    for receipt in (None, "", "  ", 1, "é" * 32769):
        with pytest.raises(ValueError):
            store.settle(POOL, "req", token, receipt)
    assert store.snapshot(POOL)["orders"][0]["status"] == "leased"


def test_unknown_pool_never_allocates(store):
    for run in (
        lambda: store.snapshot("missing"),
        lambda: store.reserve("missing", "req", AGENT, 100),
        lambda: store.take("missing", "worker"),
        lambda: store.settle("missing", "req", "token", "receipt"),
        lambda: store.revoke("missing"),
    ):
        with pytest.raises(KeyError):
            run()
