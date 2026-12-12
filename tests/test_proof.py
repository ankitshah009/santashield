"""Exercise the publisher evidence format without contacting a provider."""

import hashlib
import json
from copy import deepcopy

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview.engine import DEMO_PIN, Engine
from preview.proof import Witness, main, verify
from santashield.verify import canonical


@pytest.fixture
def snapshots():
    engine = Engine()
    try:
        start = engine.start()
        session = start["session_id"]
        ready = engine.act(session, 1, "restore")
        active = engine.act(session, 2, "activate")
        edited = engine.act(
            session,
            3,
            "edit",
            {
                "copy": "Author’s promise · livraison avant Noël 🎁\n",
                "budget_cents": 123_456,
                "market": "CA",
                "ad_account": "Another account",
                "destination": "https://evergreen.example/other",
            },
        )
        return [start, ready, active, edited]
    finally:
        engine.close()


@pytest.fixture
def witness():
    return Witness()


@pytest.fixture
def proof(snapshots, witness):
    return witness.issue(snapshots[-1])


def valid(proof, witness):
    return verify(proof, public_key=witness.public_key, approval_key=DEMO_PIN)


def test_round_trip_and_independent_chain_check(snapshots, witness):
    for revision, state in enumerate(snapshots, 1):
        evidence = json.loads(json.dumps(witness.issue(state)))
        assert valid(evidence, witness)
        payload = evidence["payload"]
        assert payload["event_count"] == payload["revision"] == revision
        assert payload["status"] == state["status"]
        assert payload["manifest"] == state["manifest"]
        previous = "0" * 64
        for index, link in enumerate(evidence["events"], 1):
            assert link["event"] == state["events"][index - 1]
            assert link["previous"] == previous and link["index"] == index
            body = {"index": index, "previous": previous, "event": link["event"]}
            previous = hashlib.sha256(canonical(body)).hexdigest()
            assert previous == link["hash"]
        assert payload["chain_tip"] == previous


def test_allowlist_and_detached_snapshot(snapshots, witness):
    state = snapshots[-1]
    state.update(api_key="secret-value", private_key="private-value")
    evidence = witness.issue(state)
    for secret in (
        state["session_id"],
        "session_id",
        "secret-value",
        "private-value",
        "private_key",
    ):
        assert secret not in json.dumps(evidence)
    state["manifest"]["payload"]["market"] = "ZZ"
    state["events"][0]["detail"] = "test"
    state["current"]["copy"] = ""
    assert valid(evidence, witness)


def test_no_embedded_key_fallback(proof, witness):
    assert witness.public_key != DEMO_PIN
    assert valid(proof, witness)
    for bad in (None, "", "fg" * 32, Witness().public_key):
        assert not verify(proof, public_key=bad, approval_key=DEMO_PIN)
        assert not verify(proof, public_key=witness.public_key, approval_key=bad)
    assert not verify(proof, public_key=DEMO_PIN, approval_key=witness.public_key)
    assert not valid(proof | {"public_key": Witness().public_key}, witness)
    assert not valid(proof | {"signature": "00" * 64}, witness)


@pytest.mark.parametrize(
    "path",
    [
        ("payload", "publisher_id"),
        ("payload", "revision"),
        ("payload", "matched"),
        ("payload", "signature_valid"),
        ("payload", "changes"),
        ("payload", "status"),
        ("payload", "current", "budget_cents"),
        ("payload", "approved", "creative_sha256"),
        ("payload", "manifest", "signature"),
        ("payload", "chain_tip"),
        ("events", 0, "event", "detail"),
        ("events", 1, "index"),
        ("events", 2, "hash"),
        ("events", 3, "previous"),
        ("events", 3, "event", "changes", 0, "current"),
    ],
)
def test_tampering(proof, witness, path):
    current = proof
    for name in path[:-1]:
        current = current[name]
    current[path[-1]] = "tampered"
    assert not valid(proof, witness)


def test_reorder_replay_truncation_and_splicing(proof, witness, snapshots):
    a, b, c, d = proof["events"]
    for links in ([b, a, c, d], [a, b, b, d], [a, b, c], [a, b, c, d, a], []):
        assert not valid(proof | {"events": links}, witness)
    earlier = witness.issue(snapshots[-2])
    assert not valid(earlier | {"events": proof["events"]}, witness)
    assert not valid(proof | {"payload": earlier["payload"]}, witness)
    # Standalone signed history has no outside checkpoint for freshness.
    assert valid(earlier, witness)


def test_rehashing_all_links_cannot_replace_the_signed_tip(proof, witness):
    proof["events"][0]["event"]["detail"] = "An edited history"
    previous = "0" * 64
    for link in proof["events"]:
        link["previous"] = previous
        previous = hashlib.sha256(
            canonical({field: link[field] for field in ("index", "previous", "event")})
        ).hexdigest()
        link["hash"] = previous
    assert not valid(proof, witness)
    proof["payload"]["chain_tip"] = previous
    assert not valid(proof, witness)


def test_witness_includes_unannounced_publisher_changes(witness):
    engine = Engine()
    try:
        session = engine.start()["session_id"]
        engine.act(session, 1, "restore")
        engine.act(session, 2, "activate")
        with engine._db as db:
            db.execute("UPDATE publisher SET creative=?, currency='CAD'", (b"new image",))
        proof = witness.issue(engine.read(session))
    finally:
        engine.close()
    assert valid(proof, witness)
    assert proof["payload"]["status"] == "paused"
    assert proof["events"][-1]["event"]["action"] == "drift"
    assert proof["events"][-1]["event"]["changed_fields"] == ["currency", "creative_sha256"]


@pytest.mark.parametrize(
    "bad", [None, [], 42, {}, {"payload": []}, {"events": None}, {"events": [None]}, {"extra": ""}]
)
def test_malformed(proof, witness, bad):
    assert not valid(bad, witness)
    if isinstance(bad, dict) and bad:
        assert not valid(proof | bad, witness)


def test_inconsistent_snapshot_rejected_even_with_a_valid_observer_signature(proof):
    observer = Ed25519PrivateKey.generate()
    pin = observer.public_key().public_bytes_raw().hex()
    for mutation in (
        lambda p: p.update(status="active"),
        lambda p: p.update(matched=True),
        lambda p: p.update(revision=False),
        lambda p: p.update(event_count=5),
        lambda p: p.update(changes=[]),
        lambda p: p["approved"].update(market="CA"),
        lambda p: p["approved"].update(copy="New"),
        lambda p: p["current"].update(copy="New"),
        lambda p: p["current"].update(session_id="private"),
        lambda p: p["manifest"].update(signature="00" * 64),
    ):
        payload = deepcopy(proof["payload"])
        mutation(payload)
        forged = proof | {
            "payload": payload,
            "public_key": pin,
            "signature": observer.sign(canonical(payload)).hex(),
        }
        assert not verify(forged, public_key=pin, approval_key=DEMO_PIN)


def test_issue_rejects_inconsistent_history_and_leaks(snapshots, witness):
    for mutation in (
        lambda e: e[0].update(revision=True),
        lambda e: e[0].update(action="edit"),
        lambda e: e[0].update(status="ready"),
        lambda e: e[0].update(changed_fields=[]),
        lambda e: e[0].update(at="not a timestamp"),
        lambda e: e[0].update(detail=snapshots[-1]["session_id"]),
        lambda e: e[0].update(detail="xai-" + "z" * 30),
        lambda e: e[0].update(session_id="extra"),
        lambda e: e[0]["changes"][0].update(approved=1),
        lambda e: e[1].update(action="activate", status="active"),
        lambda e: e[2].update(action="edit"),
        lambda e: e[3].update(action="restore"),
    ):
        state = deepcopy(snapshots[-1])
        mutation(state["events"])
        with pytest.raises(ValueError, match="^Cannot attest this publisher snapshot.$"):
            witness.issue(state)


def test_cli(tmp_path, proof, witness, capsys):
    file = tmp_path / "private-name.json"
    args = [str(file), "--public-key", witness.public_key, "--approval-key", DEMO_PIN]
    file.write_text(json.dumps(proof))
    assert main(args) == 0
    assert "paused" in capsys.readouterr().out
    assert main([*args[:-1], "private-value"]) == 1
    file.unlink()
    assert main(args) == 1
    valid_bytes = json.dumps(proof).encode()
    duplicate = b'{"public_key":"private-value",' + valid_bytes[1:]
    for malformed in (b"\xff", b"", b"[", b"null", duplicate, valid_bytes + b"[]"):
        file.write_bytes(malformed)
        assert main(args) == 1
    with pytest.raises(SystemExit) as error:
        main([*args, "--private-value"])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err
