"""Offline preview boundary tests. Synchronize overlapping requests with events, never sleeps."""

import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from preview import app, instructions, proof
from preview.engine import DEMO_PIN, SETTINGS, Engine
from santashield.ad_signer import verify_manifest
from santashield.verify import canonical

HEADERS = {"X-SantaShield": "preview", "Origin": "http://testserver"}
PRIVATE = "fictional-value-for-redaction-test"


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setenv("PREVIEW_GROK", "0")
    monkeypatch.setenv("PREVIEW_SEAL", "0")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setattr(
        instructions, "_request", Mock(side_effect=AssertionError("Unexpected outbound request"))
    )
    db = Engine()
    monkeypatch.setattr(app, "Engine", lambda: db)
    return db


@pytest.fixture
def client(database):
    with TestClient(app.create_app(), headers=HEADERS) as local:
        yield local


@pytest.fixture
def grok(database, monkeypatch):
    suggest = Mock(return_value={"budget_cents": 700_000})
    monkeypatch.setattr(instructions, "available", lambda: True)
    monkeypatch.setattr(instructions, "propose", suggest)
    with TestClient(app.create_app(), headers=HEADERS) as local:
        yield local, suggest


def start(client):
    response = client.post("/api/start", json={})
    assert response.status_code == 200
    return response.json()


def version(state):
    return {"session_id": state["session_id"], "revision": state["revision"]}


def act(client, state, action, **values):
    body = version(state) | {"action": action}
    if values:
        body["values"] = values
    return client.post("/api/act", json=body)


def read(client, state):
    return client.post("/api/read", json={"session_id": state["session_id"]}).json()


def test_local_browser_boundary_and_asset_match(client):
    config = client.get("/config")
    assert config.json()["grok"] is False
    assert config.json()["vault_status"] == "disabled"
    assert client.post("/api/connect", json={}).json() == {"vault_status": "disabled"}
    for path in ("/", "/web/index.html", "/static/style.css"):
        assert client.get(path).status_code == 404
    assert config.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in config.headers["content-security-policy"]
    assert client.get("/config", headers={"Host": "untrusted.example"}).status_code == 400
    image = client.get("/creative")
    assert image.headers["content-type"] == "image/png"
    state = start(client)
    assert hashlib.sha256(image.content).hexdigest() == state["approved"]["creative_sha256"]
    assert state["status"] == "paused" and not state["matched"]


def test_example_zip_contains_only_the_signed_campaign(client):
    response = client.get("/example.zip")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="evergreen-sample.zip"'
    with ZipFile(BytesIO(response.content)) as archive:
        assert sorted(archive.namelist()) == [
            "copy.txt",
            "creative.png",
            "launch.json",
            "manifest.json",
        ]
        assert archive.read("manifest.json") == (app.ROOT / "manifest.json").read_bytes()
        manifest = json.loads(archive.read("manifest.json"))
        assert verify_manifest(manifest, DEMO_PIN)
        payload = manifest["payload"]
        assert payload["evaluation_id"] == "eval_demo_1225"
        assert payload["budget_cents"] == 500_000
        settings = json.loads(archive.read("launch.json"))
        assert canonical(settings) == canonical({field: payload[field] for field in SETTINGS})
        for name, field in (("creative.png", "creative_sha256"), ("copy.txt", "copy_sha256")):
            assert hashlib.sha256(archive.read(name)).hexdigest() == payload[field]


@pytest.mark.parametrize(
    "endpoint", ["start", "read", "act", "sync", "suggest", "proof", "connect"]
)
def test_all_actions_require_same_origin_json_and_preview_header(client, endpoint):
    path = f"/api/{endpoint}"
    assert (
        client.post(path, json={}, headers={"Origin": "https://other.example"}).status_code == 403
    )
    assert (
        client.post(path, content="{}", headers={"Content-Type": "text/plain"}).status_code == 403
    )
    del client.headers["X-SantaShield"]
    assert client.post(path, json={}).status_code == 403


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        (b"", 400),
        (b"null", 400),
        (b"[]", 400),
        (b"\xff", 400),
        ("{}".encode("utf-16"), 400),
        (b'{"bad":', 400),
        (b'{"revision": NaN}', 400),
        (b'{"values":{"budget_cents":Infinity}}', 400),
        (b'{"revision":-Infinity}', 400),
        (b'{"revision":1,"revision":2}', 400),
        (b'{"values":{"copy":"first","copy":"second"}}', 400),
        (b"x" * 16_385, 413),
    ],
)
def test_rejects_ambiguous_malformed_or_large_requests(client, raw, status):
    response = client.post("/api/act", content=raw, headers={"Content-Type": "application/json"})
    assert response.status_code == status


def test_start_requires_empty_object_without_creating_an_unrequested_session(client, database):
    response = client.post("/api/start", json={"session_id": PRIVATE})
    assert response.status_code == 422 and PRIVATE not in response.text
    assert database._db.execute("SELECT count(*) FROM publisher").fetchone()[0] == 0
    assert start(client)["revision"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"session_id": PRIVATE},
        {"revision": True},
        {"revision": "1"},
        {"action": "publish"},
        {"status": "active"},
        {"action": "edit", "values": {"budget_cents": 0}},
        {"action": "edit", "values": {"budget_cents": True}},
        {"action": "edit", "values": {"budget_cents": 100_000_001}},
        {"action": "edit", "values": {"market": "a" * 129}},
        {"action": "edit", "values": {"ad_account": "a" * 129}},
        {"action": "edit", "values": {"copy": "x" * 501}},
        {"action": "edit", "values": {"copy": "a\u0000b"}},
        {"action": "edit", "values": {"copy": "   "}},
        {"action": "edit", "values": {"destination": "https://example.org/" + "a" * 2048}},
        {"action": "edit", "values": {"destination": f"http://{PRIVATE}"}},
        {"action": "edit", "values": {"approved": PRIVATE}},
    ],
)
def test_invalid_action_neither_changes_state_nor_echoes_values(client, changes):
    state = start(client)
    response = client.post("/api/act", json=version(state) | {"action": "restore"} | changes)
    assert response.status_code == 422
    assert PRIVATE not in response.text
    assert read(client, state) == state


def test_valid_edit_limits_preserve_newlines_and_exact_copy(client):
    scope = {
        "copy": "a" * 498 + "\r\n",
        "destination": "https://example.org/".ljust(2048, "a"),
        "market": "b" * 128,
        "ad_account": "c" * 128,
        "budget_cents": 100_000_000,
    }
    updated = act(client, start(client), "edit", **scope)
    assert updated.status_code == 200
    assert scope.items() <= updated.json()["current"].items()


def test_peer_tab_waits_until_commit_and_cannot_apply_a_stale_action(client, monkeypatch):
    state = start(client)
    waiting, notified = Event(), Event()

    async def observe(awaitable, *, timeout):
        waiting.set()
        value = await asyncio.wait_for(awaitable, timeout=timeout)
        notified.set()
        return value

    # Instrument this route's wait only, leaving TestClient's event loop untouched.
    monkeypatch.setattr(
        app, "asyncio", SimpleNamespace(wait_for=observe, get_running_loop=asyncio.get_running_loop)
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(client.post, "/api/sync", json=version(state))
        assert waiting.wait(10)
        ready = act(client, state, "restore").json()
        assert pending.result(timeout=15).json() == ready
    assert notified.is_set() and ready["status"] == "ready"
    assert client.post("/api/sync", json=version(state)).json() == ready
    assert act(client, state, "edit", budget_cents=900_000).status_code == 409
    assert client.post("/api/proof", json=version(state)).status_code == 409
    assert read(client, state) == ready


def test_unknown_sessions_cannot_be_read_used_or_exported(client):
    state = version(start(client)) | {"session_id": "0" * 32}
    assert client.post("/api/read", json={"session_id": state["session_id"]}).status_code == 404
    assert act(client, state, "restore").status_code == 404
    for path in ("sync", "proof"):
        assert client.post(f"/api/{path}", json=state).status_code == 404


def test_proof_covers_approved_and_saved_state_but_omits_the_session_token(client):
    keys = client.get("/config").json()
    assert keys["witness_key"] != keys["approval_key"]
    initial = start(client)
    assert act(client, initial, "activate").status_code == 409
    ready = act(client, initial, "restore").json()
    active = act(client, ready, "activate").json()
    assert act(client, ready, "activate").status_code == 409
    paused = act(client, active, "edit", budget_cents=500_001).json()
    assert paused["status"] == "paused"
    response = client.post("/api/proof", json=version(paused))
    assert response.status_code == 200
    assert paused["session_id"] not in response.text
    bundle = response.json()
    pins = {"public_key": keys["witness_key"], "approval_key": keys["approval_key"]}
    assert proof.verify(bundle, **pins)
    assert bundle["payload"]["current"] == paused["current"]
    assert bundle["payload"]["status"] == "paused"
    assert [entry["event"] for entry in bundle["events"]] == paused["events"]
    bundle["payload"]["status"] = "active"
    assert not proof.verify(bundle, **pins)


def test_server_rereads_saved_rows_before_activation_and_export(client, database):
    ready = act(client, start(client), "restore").json()
    with database._db as db:
        db.execute("UPDATE publisher SET budget_cents=5000000")
    assert act(client, ready, "activate").status_code == 409
    changed = read(client, ready)
    assert changed["status"] == "paused" and changed["events"][-1]["action"] == "drift"
    assert changed["current"]["budget_cents"] == 5_000_000
    with database._db as db:
        db.execute("UPDATE publisher SET market='CA'")
    assert client.post("/api/proof", json=version(changed)).status_code == 409
    assert read(client, changed)["current"]["market"] == "CA"


def test_server_reverifies_bundle_before_releasing_it(client, monkeypatch):
    original = proof.Witness.issue

    def altered(witness, state):
        bundle = original(witness, state)
        bundle["events"][0]["event"]["detail"] = PRIVATE
        return bundle

    monkeypatch.setattr(proof.Witness, "issue", altered)
    response = client.post("/api/proof", json=version(start(client)))
    assert response.status_code == 409
    assert PRIVATE not in response.text and "signature" not in response.json()


def test_grok_disabled_even_with_consent(client, monkeypatch):
    blocked = Mock(side_effect=AssertionError("Grok is disabled"))
    monkeypatch.setattr(instructions, "propose", blocked)
    body = version(start(client)) | {"note": PRIVATE, "consent": True}
    assert client.post("/api/suggest", json=body).status_code == 403
    blocked.assert_not_called()


@pytest.mark.parametrize("note", ["", " \n\t", "a\u0000b", "a" * 501, 5])
def test_invalid_notes_never_reach_suggestion_provider(grok, note):
    client, propose = grok
    body = version(start(client)) | {"note": note, "consent": True}
    assert client.post("/api/suggest", json=body).status_code == 422
    propose.assert_not_called()


def test_revision_limit_keeps_final_evidence_available_and_prevents_more_edits(grok):
    client, propose = grok
    state = start(client)
    for revision in range(2, 129):
        state = act(client, state, "restore").json()
        assert state["revision"] == revision
    for action in ("activate", "restore", "edit"):
        edits = {"budget_cents": 10_000} if action == "edit" else {}
        response = act(client, state, action, **edits)
        assert response.status_code == 409 and "limit" in response.json()["detail"]
    assert act(client, state | {"revision": 127}, "activate").status_code == 409
    body = version(state) | {"note": "Change budget", "consent": True}
    assert client.post("/api/suggest", json=body).status_code == 409
    propose.assert_not_called()
    assert read(client, state) == state
    assert client.post("/api/proof", json=version(state)).json()["payload"]["revision"] == 128
    assert act(client, start(client), "restore").status_code == 200


def test_suggestions_require_consent_and_never_apply_edits(grok):
    client, propose = grok
    state = start(client)
    body = version(state) | {"note": "Set budget to $7000", "consent": True}
    assert client.post("/api/suggest", json=body | {"consent": False}).status_code == 403
    assert client.post("/api/suggest", json=body | {"consent": 1}).status_code == 422
    assert client.post("/api/suggest", json=body | {"revision": 10}).status_code == 409
    propose.assert_not_called()
    assert client.post("/api/suggest", json=body).json() == {
        "revision": 1,
        "values": {"budget_cents": 700_000},
    }
    propose.assert_called_once_with(body["note"])
    propose.side_effect = ValueError(PRIVATE)
    error = client.post("/api/suggest", json=body)
    assert error.status_code == 502 and PRIVATE not in error.text
    assert read(client, state) == state


def test_pending_suggestion_is_discarded_after_a_peer_edit(grok):
    client, propose = grok
    entered, release = Event(), Event()

    def delayed(note):
        entered.set()
        assert release.wait(15)
        return {"copy": PRIVATE}

    propose.side_effect = delayed
    initial = start(client)
    body = version(initial) | {"note": "Suggest new copy", "consent": True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(client.post, "/api/suggest", json=body)
        try:
            assert entered.wait(10)
            assert client.post("/api/suggest", json=body).status_code == 429
            ready = act(client, initial, "restore").json()
        finally:
            release.set()
        response = pending.result(timeout=15)
    assert response.status_code == 409 and PRIVATE not in response.text
    assert read(client, initial) == ready
