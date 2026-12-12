"""The publisher is real SQLite state, isolated from both the approval and the browser."""

import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import engine
from santashield.ad_signer import verify_manifest
from santashield.verify import canonical


@pytest.fixture
def sandbox():
    instance = engine.Engine()
    try:
        yield instance
    finally:
        instance.close()


def test_real_signed_manifest_and_exact_initial_readback(sandbox):
    state = sandbox.start()
    assert len(bytes.fromhex(state["session_id"])) == 16
    assert state["revision"] == 1 and state["status"] == "paused"
    assert state["signature_valid"] and not state["matched"]
    assert verify_manifest(state["manifest"], engine.DEMO_PIN)
    signed = state["manifest"]["payload"]
    for field in engine.SETTINGS:
        assert state["approved"][field] == signed[field]
    assert state["current"]["creative_sha256"] == signed["creative_sha256"]
    assert hashlib.sha256(state["current"]["copy"].encode()).hexdigest() == signed["copy_sha256"]
    assert state["changes"] == [
        {"field": "budget_cents", "approved": 500_000, "current": 5_000_000}
    ]
    assert state["events"][0]["changes"] == state["changes"]
    assert sandbox.read(state["session_id"]) == state


def test_restore_never_auto_activates_and_changed_revision_cannot_be_replayed(sandbox):
    initial = sandbox.start()
    session = initial["session_id"]
    with pytest.raises(RuntimeError):
        sandbox.act(session, 1, "activate")
    ready = sandbox.act(session, 1, "restore")
    assert ready["current"] == ready["approved"]
    assert ready["status"] == "ready" and ready["matched"]
    assert ready["changes"] == []
    live = sandbox.act(session, 2, "activate")
    assert live["status"] == "active" and live["publisher_id"] == initial["publisher_id"]
    with pytest.raises(RuntimeError):
        sandbox.act(session, 2, "activate")
    with pytest.raises(RuntimeError):
        sandbox.act(session, 3, "activate")
    restored = sandbox.act(session, 3, "restore")
    assert restored["status"] == "ready"
    assert [e["action"] for e in restored["events"]] == ["start", "restore", "activate", "restore"]
    assert [e["revision"] for e in restored["events"]] == [1, 2, 3, 4]
    assert restored["events"][0]["changes"] == initial["changes"]


def test_browser_cannot_rewrite_approval_history_or_affect_another_session(sandbox):
    a, b = sandbox.start(), sandbox.start()
    assert a["publisher_id"] != b["publisher_id"]
    a["approved"]["budget_cents"] = 0
    a["manifest"]["payload"]["budget_cents"] = 0
    a["events"][0]["changes"][0]["approved"] = 0
    fresh = sandbox.act(a["session_id"], 1, "restore")
    assert fresh["current"]["budget_cents"] == 500_000
    assert fresh["events"][0]["changes"][0]["approved"] == 500_000
    assert verify_manifest(fresh["manifest"], engine.DEMO_PIN)
    assert sandbox.read(b["session_id"]) == b


def test_edits_accumulate_and_full_matches_still_need_activation(sandbox):
    session = sandbox.start()["session_id"]
    first = sandbox.act(session, 1, "edit", {"budget_cents": 1, "market": "CA"})
    assert first["events"][-1]["changed_fields"] == ["market", "budget_cents"]
    second = sandbox.act(session, 2, "edit", {"budget_cents": 100_000_000})
    assert second["current"]["market"] == "CA"
    assert second["events"][1]["changes"] == first["changes"]
    assert second["events"][-1]["changes"] == second["changes"]
    ready = sandbox.act(session, 3, "edit", {"budget_cents": 500_000, "market": "US"})
    assert ready["matched"] and ready["status"] == "ready"
    sandbox.act(session, 4, "activate")
    edited = sandbox.act(session, 5, "edit", {"copy": ready["approved"]["copy"] + "\n"})
    assert edited["status"] == "paused" and edited["events"][-1]["changed_fields"] == ["copy"]
    assert edited["current"]["copy_sha256"] != edited["approved"]["copy_sha256"]
    assert edited["changes"][0]["current"].endswith("\n")


@pytest.mark.parametrize(
    "values",
    [
        None,
        {},
        [],
        {"active": True},
        {"creative_sha256": "f" * 64},
        {"platform": "search"},
        {"budget_cents": 0},
        {"budget_cents": 100_000_001},
        {"budget_cents": 5000.0},
        {"budget_cents": True},
        {"budget_cents": "100"},
        {"copy": " "},
        {"copy": "a" * 10001},
        {"destination": "https://person@example.org"},
        {"destination": "http://example.org"},
        {"destination": "https:///missing-host"},
        {"market": " US"},
        {"ad_account": ""},
    ],
)
def test_invalid_edits_leave_both_the_publisher_and_history_unchanged(sandbox, values):
    before = sandbox.start()
    with pytest.raises(ValueError):
        sandbox.act(before["session_id"], 1, "edit", values)
    assert sandbox.read(before["session_id"]) == before


@pytest.mark.parametrize(
    ("column", "value", "field"),
    [
        ("budget_cents", 500_001, "budget_cents"),
        ("copy", "New claim", "copy"),
        ("creative", b"replaced outside the review", "creative_sha256"),
        ("platform", "search", "platform"),
        ("market", "CA", "market"),
        ("ad_account", "other", "ad_account"),
        ("destination", "https://example.org/new", "destination"),
        ("currency", "CAD", "currency"),
        ("evaluation_id", "different", "evaluation_id"),
    ],
)
def test_external_write_is_discovered_by_read_and_pauses_once(sandbox, column, value, field):
    session = sandbox.start()["session_id"]
    sandbox.act(session, 1, "restore")
    sandbox.act(session, 2, "activate")
    with sandbox._db as db:
        db.execute(f"UPDATE publisher SET {column}=? WHERE session_id=?", (value, session))
    changed = sandbox.read(session)
    assert changed["status"] == "paused" and not changed["matched"]
    assert changed["revision"] == 4
    assert changed["events"][-1]["action"] == "drift"
    assert changed["events"][-1]["changed_fields"] == [field]
    assert db.execute("SELECT active FROM publisher").fetchone()[0] == 0
    assert sandbox.read(session) == changed
    assert sandbox.act(session, 4, "restore")["status"] == "ready"


def test_activation_refetches_and_records_drift_even_when_the_request_fails(sandbox):
    session = sandbox.start()["session_id"]
    sandbox.act(session, 1, "restore")
    with sandbox._db as db:
        db.execute("UPDATE publisher SET destination='https://alternate.example'")
    with pytest.raises(RuntimeError):
        sandbox.act(session, 2, "activate")
    assert db.execute("SELECT active FROM publisher").fetchone()[0] == 0
    observed = sandbox.read(session)
    assert observed["status"] == "paused"
    assert observed["revision"] == 3 and observed["events"][-1]["action"] == "drift"


def test_parallel_double_click_consumes_ready_revision_once(sandbox):
    session = sandbox.start()["session_id"]
    sandbox.act(session, 1, "restore")
    barrier = Barrier(6, timeout=10)

    def activate(_):
        barrier.wait()
        try:
            return sandbox.act(session, 2, "activate")["status"]
        except RuntimeError:
            return "stale"

    with ThreadPoolExecutor(max_workers=barrier.parties) as pool:
        outcomes = list(pool.map(activate, range(barrier.parties)))
    assert sorted(outcomes) == ["active", *(["stale"] * 5)]
    assert sandbox.read(session)["revision"] == 3


def test_oldest_demo_sessions_expire_with_their_history(sandbox, monkeypatch):
    monkeypatch.setattr(engine, "MAX_SESSIONS", 2)
    expired = sandbox.start()["session_id"]
    other = sandbox.start()
    sandbox.start()
    with pytest.raises(KeyError):
        sandbox.read(expired)
    with pytest.raises(KeyError):
        sandbox.act(expired, 1, "restore")
    assert sandbox.read(other["session_id"]) == other
    assert sandbox._db.execute("SELECT count(*) FROM events").fetchone()[0] == 2


def test_replacement_signer_with_valid_signature_cannot_replace_the_pin(tmp_path, monkeypatch):
    receipt = json.loads((engine.HERE / "manifest.json").read_bytes())
    replacement = Ed25519PrivateKey.generate()
    receipt["signature"] = replacement.sign(canonical(receipt["payload"])).hex()
    receipt["public_key"] = replacement.public_key().public_bytes_raw().hex()
    assert verify_manifest(receipt)
    (tmp_path / "manifest.json").write_text(json.dumps(receipt))
    monkeypatch.setattr(engine, "HERE", tmp_path)
    with pytest.raises(ValueError, match="signature"):
        engine.Engine()


@pytest.mark.parametrize("name", ["copy.txt", "creative.png", "launch.json", "clearance.json"])
def test_refuse_to_start_with_mismatched_reference_files(tmp_path, monkeypatch, name):
    folder = shutil.copytree(engine.SAMPLE, tmp_path / "campaign")
    path = folder / name
    if name.endswith(".json"):
        path.write_bytes(path.read_bytes().replace(b"500000", b"500001"))
    else:
        path.write_bytes(path.read_bytes() + b"!")
    monkeypatch.setattr(engine, "SAMPLE", folder)
    with pytest.raises(ValueError, match="differ"):
        engine.Engine()
