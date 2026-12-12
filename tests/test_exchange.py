"""Local, independent exchange checks. No external services or ad operations."""

import hashlib
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import exchange
from preview.engine import DEMO_PIN
from preview.exchange import Exchange, Issuer
from santashield.verify import canonical

MANIFEST = json.loads((Path(__file__).resolve().parents[1] / "preview/manifest.json").read_bytes())
SCOPE = hashlib.sha256(canonical(MANIFEST)).hexdigest()
POOL = "toy-sale-1"
AGENT = "Evergreen Search"
SEED = bytes(range(32))


@pytest.fixture
def store(tmp_path):
    return tmp_path / "isolated" / "exchange.sqlite"


@pytest.fixture
def registered(store):
    sink = Exchange(store)
    sink.register(POOL, MANIFEST, DEMO_PIN, Issuer(SEED).public_key)
    return sink


def ticket(request_id="R1", cents=100_000, agent=AGENT, ttl=30, pool=POOL):
    return Issuer(SEED).issue(pool, SCOPE, request_id, agent, cents, ttl)


def sign(payload):
    signature = Ed25519PrivateKey.from_private_bytes(SEED).sign(canonical(payload))
    return {"payload": payload, "signature": signature.hex()}


def test_issuer_persistence_and_minimal_ticket():
    assert Issuer().public_key != Issuer().public_key
    assert Issuer(SEED).public_key == Issuer(bytes(range(32))).public_key
    value = json.loads(json.dumps(ticket()))
    assert set(value) == {"payload", "signature"}
    assert set(value["payload"]) == {
        "pool",
        "scope",
        "request_id",
        "agent",
        "cents",
        "kind",
        "audience",
        "expires_at_ms",
    }
    assert SEED.hex() not in json.dumps(value)


@pytest.mark.parametrize("bad", [b"", bytes(31), bytes(33), "a" * 32, False])
def test_invalid_seed_rejected(bad):
    with pytest.raises(ValueError):
        Issuer(bad)


def test_lost_response_restart_and_conflicting_retries(registered, store):
    first = registered.send(ticket())
    reopened = Exchange(store)
    reopened.register(POOL, MANIFEST, DEMO_PIN, Issuer(SEED).public_key)
    assert reopened.send(ticket(ttl=100)) == first
    for altered in (ticket(cents=1), ticket(agent="Social Media")):
        with pytest.raises(RuntimeError, match="Conflicting"):
            reopened.send(altered)
    second = reopened.send(ticket("R2", cents=400_000))
    assert second != first
    assert reopened.send(ticket("R2", cents=400_000)) == second
    with pytest.raises(RuntimeError, match="budget"):
        reopened.send(ticket("R3", cents=1))
    assert registered.report(POOL) == {
        "pool": POOL,
        "revoked": False,
        "delivered_cents": 500_000,
        "receipts": [
            {"request_id": "R1", "agent": AGENT, "cents": 100_000, "receipt": first},
            {"request_id": "R2", "agent": AGENT, "cents": 400_000, "receipt": second},
        ],
    }


def test_registration_pins_approval_and_issuer(registered):
    issuer = Issuer(SEED)
    altered = MANIFEST | {"payload": MANIFEST["payload"] | {"budget_cents": 900_000}}
    for manifest, pin, key in (
        (MANIFEST, None, issuer.public_key),
        (MANIFEST, "00" * 32, issuer.public_key),
        (altered, DEMO_PIN, issuer.public_key),
        (MANIFEST, DEMO_PIN, None),
        (None, DEMO_PIN, issuer.public_key),
    ):
        with pytest.raises(ValueError):
            registered.register(POOL, manifest, pin, key)
    with pytest.raises(RuntimeError):
        registered.register(POOL, MANIFEST, DEMO_PIN, Issuer().public_key)
    other = sign(altered["payload"]) | {"public_key": issuer.public_key}
    with pytest.raises(RuntimeError):
        registered.register(POOL, other, issuer.public_key, issuer.public_key)
    with pytest.raises(RuntimeError, match="scope"):
        registered.send(issuer.issue(POOL, "ab" * 32, "R1", AGENT, 1))
    assert not registered.report(POOL)["receipts"]


def test_revoke_prevents_new_effects_but_retains_receipts(store, registered):
    first = registered.send(ticket())
    pending = ticket("R2")
    registered.revoke(POOL)
    restarted = Exchange(store)
    restarted.revoke(POOL)
    restarted.register(POOL, MANIFEST, DEMO_PIN, Issuer(SEED).public_key)
    assert restarted.report(POOL)["revoked"] is True
    assert restarted.send(ticket(ttl=60)) == first
    with pytest.raises(RuntimeError, match="revoked"):
        restarted.send(pending)
    assert restarted.report(POOL)["delivered_cents"] == 100_000
    restarted.register("separate", MANIFEST, DEMO_PIN, Issuer(SEED).public_key)
    assert restarted.send(ticket(pool="separate")) != first
    assert restarted.report("separate")["revoked"] is False


def test_expiry_applies_at_commit_attempt_including_retries(registered, monkeypatch):
    now = 200_000
    monkeypatch.setattr(exchange, "_now_ms", lambda: now)
    first = ticket(ttl=0.25)
    later = ticket("R2", ttl=0.25)
    now += 249
    receipt = registered.send(first)
    now += 1
    for value in (first, later):
        with pytest.raises(RuntimeError, match="expired"):
            registered.send(value)
    assert registered.send(ticket()) == receipt
    assert registered.report(POOL)["delivered_cents"] == 100_000


@pytest.mark.parametrize("bad", [True, -1, 0, float("nan"), float("inf"), "5", 10**100])
def test_invalid_lifetime(bad):
    with pytest.raises(ValueError):
        ticket(ttl=bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "other"},
        {"audience": "other"},
        {"pool": "has space"},
        {"request_id": "x/y"},
        {"request_id": "x" * 129},
        {"cents": True},
        {"cents": 1.0},
        {"cents": -1},
        {"cents": 0},
        {"cents": 2**53},
        {"agent": ""},
        {"agent": " Bob"},
        {"agent": "Agent\nBob"},
        {"scope": "z" * 64},
        {"expires_at_ms": False},
        {"extra": 1},
    ],
)
def test_exchange_validates_even_authentically_signed_bad_input(registered, bad):
    malformed = sign(ticket()["payload"] | bad)
    with pytest.raises(ValueError):
        registered.send(malformed)
    assert registered.report(POOL)["delivered_cents"] == 0


def test_ticket_tampering_and_unknown_pool(registered):
    baseline = ticket()
    forged = Issuer().issue(POOL, SCOPE, "R1", AGENT, 1)
    for altered in (
        None,
        [],
        {},
        forged,
        baseline | {"signature": "xx"},
        baseline | {"public_key": Issuer().public_key},
        baseline | {"payload": baseline["payload"] | {"cents": 1}},
        baseline | {"payload": baseline["payload"] | {"request_id": "R2"}},
    ):
        with pytest.raises(ValueError):
            registered.send(altered)
    for operation in (registered.report, registered.revoke):
        with pytest.raises(KeyError):
            operation("missing")
    with pytest.raises(KeyError):
        registered.send(ticket(pool="missing"))
    assert not registered.report(POOL)["receipts"]


def test_duplicate_threads_return_one_stable_receipt(registered):
    start = Barrier(8, timeout=15)

    def worker(index):
        value = ticket(ttl=30 + index)
        start.wait()
        return registered.send(value)

    with ThreadPoolExecutor(max_workers=start.parties) as pool:
        receipts = list(pool.map(worker, range(start.parties)))
    assert len(set(receipts)) == 1
    assert registered.report(POOL)["delivered_cents"] == 100_000


def _deliver(job):
    path, value = job
    try:
        return Exchange(path).send(value)
    except RuntimeError as exc:
        if "budget" not in str(exc):
            raise
        return None


def test_independent_processes_enforce_the_same_cap(registered, store):
    jobs = [(store, ticket(f"request-{i}", cents=100_000, ttl=120)) for i in range(16)]
    with ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        outcomes = list(pool.map(_deliver, jobs))
    receipts = registered.report(POOL)["receipts"]
    assert len(receipts) == len(set(outcomes) - {None}) == 5
    assert {item["receipt"] for item in receipts} == set(outcomes) - {None}
    assert registered.report(POOL)["delivered_cents"] == 500_000
