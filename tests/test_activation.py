"""Operator approval at the activation boundary, with all vault access replaced."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from preview import activation, app
from preview.engine import DEMO_PIN, Engine
from santashield import providers
from santashield.verify import canonical

HEADERS = {"X-SantaShield": "preview", "Origin": "http://testserver"}
OPERATOR = "op://Mock/Operator/field"
FINANCE = "op://Mock/Finance/field"


@pytest.fixture(autouse=True)
def vault(monkeypatch):
    monkeypatch.setenv("PREVIEW_GROK", "0")
    monkeypatch.setenv("PREVIEW_SEAL", "1")
    monkeypatch.setenv("SANTASHIELD_ANALYST", "local")
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    monkeypatch.setenv("SANTASHIELD_OP_REF", OPERATOR)
    monkeypatch.setenv("SANTASHIELD_CLOSEOUT_REF", FINANCE)
    monkeypatch.setattr(app, "_vault_probe", Mock(return_value="configured"))
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("Unexpected CLI")))
    fake = Mock(return_value=Ed25519PrivateKey.generate())
    monkeypatch.setattr(providers, "_vault_key", fake)
    return fake


@pytest.fixture
def client(monkeypatch, tmp_path):
    db = Engine()
    monkeypatch.setattr(app, "Engine", lambda: db)
    with TestClient(app.create_app(race_dir=tmp_path), headers=HEADERS) as browser:
        yield browser, db


def version(state):
    return {"session_id": state["session_id"], "revision": state["revision"]}


def act(browser, state, action="activate", **extra):
    return browser.post("/api/act", json=version(state) | {"action": action} | extra)


def ready(browser):
    start = browser.post("/api/start", json={}).raise_for_status().json()
    return act(browser, start, "restore").raise_for_status().json()


def test_only_an_exact_match_at_the_current_revision_reaches_vault(client, vault):
    browser, db = client
    assert browser.get("/config").json()["sealing"] is True
    initial = browser.post("/api/start", json={}).json()
    assert act(browser, initial).status_code == 409
    state = act(browser, initial, "restore").json()
    assert act(browser, initial).status_code == 409
    assert act(browser, state, values={"budget_cents": 500_000}).status_code == 422
    assert act(browser, state, activation={"signature": "spoof"}).status_code == 422
    with pytest.raises(RuntimeError):
        db.act(state["session_id"], state["revision"], "activate")
    with db._db as conn:
        conn.execute("UPDATE publisher SET market='CA'")
    assert act(browser, state).status_code == 409
    vault.assert_not_called()


def test_receipt_lifecycle_and_binding(client, vault):
    browser, db = client
    state = ready(browser)
    active = act(browser, state).raise_for_status().json()
    assert active["status"] == "active"
    signed = active["activation"]
    payload = signed["payload"]
    key = vault.return_value.public_key().public_bytes_raw().hex()
    assert signed["manifest"] == state["manifest"]
    assert payload["manifest_sha256"] == hashlib.sha256(canonical(state["manifest"])).hexdigest()
    assert payload["kind"] == "santashield-activation-v1" and payload["action"] == "activate"
    assert payload["revision"] == 2 and payload["activation_revision"] == active["revision"] == 3
    assert payload["publisher_id"] == state["publisher_id"]
    assert payload["budget_cents"] == 500_000 and payload["currency"] == "USD"
    assert activation.verify(signed, signer_key=key, approval_key=DEMO_PIN)
    assert state["session_id"] not in json.dumps(signed) and "op://" not in json.dumps(signed)
    assert browser.post("/api/read", json={"session_id": state["session_id"]}).json() == active
    assert browser.post("/api/sync", json=version(state)).json() == active
    assert act(browser, state).status_code == 409 and act(browser, active).status_code == 409
    vault.assert_called_once_with(OPERATOR)
    changed = act(browser, active, "edit", values={"budget_cents": 500_001}).json()
    assert changed["status"] == "paused" and "activation" not in changed
    next_ready = act(browser, changed, "restore").json()
    with pytest.raises(RuntimeError):
        db.act(
            next_ready["session_id"],
            next_ready["revision"],
            "activate",
            authorization=(signed, key),
        )
    other = ready(browser)
    with pytest.raises(RuntimeError):
        db.act(other["session_id"], other["revision"], "activate", authorization=(signed, key))
    activated = act(browser, next_ready).json()
    assert activated["activation"]["payload"]["revision"] == next_ready["revision"]
    restored = act(browser, activated, "restore").json()
    assert restored["status"] == "ready" and "activation" not in restored


@pytest.mark.parametrize("edit", ["none", "peer", "drift", "identical"])
def test_inflight_activation_deduplicates_and_rechecks_after_unlock(client, vault, edit):
    browser, db = client
    state = ready(browser)
    started, release = Event(), Event()

    def wait_for_unlock(ref):
        assert ref == OPERATOR
        started.set()
        assert release.wait(15)
        return vault.return_value

    vault.side_effect = wait_for_unlock
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(act, browser, state)
        try:
            assert started.wait(10)
            assert act(browser, state).status_code == 409
            if edit == "peer":
                assert (
                    act(browser, state, "edit", values={"copy": "New promise"}).status_code == 200
                )
            elif edit == "identical":
                assert act(browser, state, "restore").status_code == 200
            elif edit == "drift":
                with db._db as conn:
                    conn.execute("UPDATE publisher SET creative=?", (b"unexpected image",))
        finally:
            release.set()
        response = future.result(timeout=15)
    vault.assert_called_once_with(OPERATOR)
    current = db.read(state["session_id"])
    if edit == "none":
        assert response.status_code == 200 and response.json() == current
        assert "activation" in current
    else:
        assert response.status_code == 409 and "signature" not in response.text
        assert current["status"] != "active" and "activation" not in current


def test_failure_cannot_activate_or_leak_and_operator_may_retry(client, vault):
    browser, db = client
    state = ready(browser)
    vault.side_effect = providers.ProviderError("private-error")
    error = act(browser, state)
    assert error.status_code == 503 and "private-error" not in error.text
    assert db.read(state["session_id"]) == state
    vault.side_effect = None
    assert act(browser, state).status_code == 200


def test_wrong_signature_is_refused(client, monkeypatch):
    browser, db = client
    state = ready(browser)
    monkeypatch.setattr(providers.Providers, "sign", lambda self, data: "00" * 64)
    assert act(browser, state).status_code == 503
    assert db.read(state["session_id"]) == state


@pytest.mark.parametrize("gated", [True, False])
def test_no_local_fallback_if_sealing_requested(tmp_path, monkeypatch, vault, gated):
    monkeypatch.setenv("SANTASHIELD_VAULT", "local")
    monkeypatch.setenv("PREVIEW_SEAL", "1" if gated else "0")
    with TestClient(app.create_app(race_dir=tmp_path), headers=HEADERS) as browser:
        response = act(browser, ready(browser))
        assert response.status_code == (503 if gated else 200)
        assert "activation" not in response.json()
    vault.assert_not_called()


@pytest.mark.parametrize("configured", [True, False])
def test_independent_reference_overrides_are_lazy(monkeypatch, vault, tmp_path, configured):
    if not configured:
        monkeypatch.delenv("SANTASHIELD_CLOSEOUT_REF", raising=False)
    instances = []

    def record(**kwargs):
        instance = providers.Providers(**kwargs)
        instances.append(instance)
        return instance

    monkeypatch.setattr(app, "Providers", record)
    with TestClient(app.create_app(race_dir=tmp_path), headers=HEADERS):
        vault.assert_not_called()
        activation_provider, finance_provider = instances
        assert activation_provider is not finance_provider
        activation_provider.sign(b"activation fixture")
        finance_provider.sign(b"finance fixture")
    assert [call.args[0] for call in vault.call_args_list] == [
        OPERATOR,
        FINANCE if configured else OPERATOR,
    ]


def test_offline_verification_requires_both_pins_and_exact_record(client, vault, tmp_path, capsys):
    browser, _ = client
    signed = act(browser, ready(browser)).json()["activation"]
    key = vault.return_value.public_key().public_bytes_raw().hex()
    vault.reset_mock()
    for wrong in (None, "", "00" * 32):
        assert not activation.verify(signed, signer_key=wrong, approval_key=DEMO_PIN)
        assert not activation.verify(signed, signer_key=key, approval_key=wrong)
    for field, value in (
        ("budget_cents", True),
        ("action", "publish"),
        ("kind", "other"),
        ("activation_revision", 9),
        ("manifest_sha256", "f" * 64),
    ):
        altered = deepcopy(signed)
        altered["payload"][field] = value
        altered["signature"] = vault.return_value.sign(canonical(altered["payload"])).hex()
        assert not activation.verify(altered, signer_key=key, approval_key=DEMO_PIN)
    path = tmp_path / "activation.json"
    args = [str(path), "--signer-key", key, "--approval-key", DEMO_PIN]
    raw = json.dumps(signed).encode()
    path.write_bytes(raw)
    assert activation.main(args) == 0
    assert "Verified" in capsys.readouterr().out
    for bad in (b"", b"private", b"null", b'{"signature":"private",' + raw[1:], raw + b"[]"):
        path.write_bytes(bad)
        assert activation.main(args) == 1
    assert "private" not in capsys.readouterr().err
    vault.assert_not_called()
