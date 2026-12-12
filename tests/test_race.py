"""The real subprocess path, controller restarts and the optional closeout boundary."""

import json
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from preview import app, audit, race, reconcile, seal
from preview.engine import DEMO_PIN
from santashield import providers

HEADERS = {"X-SantaShield": "preview", "Origin": "http://testserver"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("PREVIEW_SEAL", "0")
    monkeypatch.setenv("PREVIEW_GROK", "0")
    monkeypatch.setattr(app, "_vault_probe", Mock(return_value="configured"))
    monkeypatch.setattr(providers, "_vault_key", Mock(side_effect=AssertionError("Real vault")))


def client(root: Path) -> TestClient:
    return TestClient(app.create_app(race_dir=root), headers=HEADERS)


def advance(browser, action, **fields):
    return browser.post("/api/race", json={"action": action, **fields})


def check(record, config, tmp_path):
    assert audit.verify(record, public_key=config["audit_key"], approval_key=DEMO_PIN)
    assert "token" not in json.dumps(record)
    assert "seed" not in json.dumps(record)
    assert record["receipts"] == 2
    assert record["processes"] == 4
    assert record["cap_cents"] == 500_000
    assert record["delivered_cents"] == 400_000
    assert record["available_cents"] == 100_000
    assert record["reconciliation"] == reconcile.read(record["pool"], tmp_path)


def test_lost_ack_survives_restart_and_late_request_fails(tmp_path, monkeypatch):
    with client(tmp_path) as browser:
        config = browser.get("/config").json()
        assert config["sealing"] is False
        started = advance(browser, "run").raise_for_status().json()
        check(started, config, tmp_path)
        assert started["phase"] == "interrupted"
        assert started["reconciliation"]["unacknowledged_cents"] == 200_000
        assert started["reserved_cents"] == started["committed_cents"] == 200_000
        assert sum(row["reason"] == "budget_exceeded" for row in started["orders"]) == 2
        pool = started["pool"]
        assert advance(browser, "revoke", pool=pool).status_code == 409
        assert (
            browser.post(
                "/api/seal", json={"pool": pool, "signature": started["signature"]}
            ).status_code
            == 403
        )
    assert (tmp_path / "issuer.seed").stat().st_mode & 0o077 == 0
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    monkeypatch.setenv("SANTASHIELD_OP_REF", "op://SantaShield/Closeout/password")
    monkeypatch.setenv("PREVIEW_SEAL", "1")
    vault = Mock(return_value=Ed25519PrivateKey.generate())
    monkeypatch.setattr(providers, "_vault_key", vault)
    with client(tmp_path) as browser:
        config2 = browser.get("/config").json()
        assert config2["audit_key"] != config["audit_key"] and config2["sealing"]
        recovered = advance(browser, "recover", pool=pool).raise_for_status().json()
        check(recovered, config2, tmp_path)
        assert recovered["phase"] == "recovered"
        assert recovered["reconciliation"]["status"] == "balanced"
        assert recovered["exchange"] == started["exchange"]
        assert sum(row["attempts"] == 2 for row in recovered["orders"]) == 1
        assert advance(browser, "recover", pool=pool).json()["orders"] == recovered["orders"]
        assert (
            browser.post(
                "/api/seal", json={"pool": pool, "signature": recovered["signature"]}
            ).status_code
            == 409
        )
        revoked = advance(browser, "revoke", pool=pool).raise_for_status().json()
        check(revoked, config2, tmp_path)
        assert revoked["orders"][-1]["reason"] == "revoked"
        assert revoked["exchange"]["receipts"] == started["exchange"]["receipts"]
        assert advance(browser, "recover", pool=pool).status_code == 409
        assert (
            browser.post("/api/seal", json={"pool": pool, "signature": "0" * 128}).status_code
            == 409
        )
        vault.assert_not_called()
        payload = {"pool": pool, "signature": revoked["signature"]}
        vault.side_effect = providers.ProviderError("private details")
        failure = browser.post("/api/seal", json=payload)
        assert failure.status_code == 503 and "private details" not in failure.text
        vault.side_effect = None
        envelope = browser.post("/api/seal", json=payload).raise_for_status().json()
        assert envelope["audit"] == revoked
        assert seal.verify(
            envelope,
            auditor_key=config2["audit_key"],
            signer_key=envelope["public_key"],
            approval_key=DEMO_PIN,
        )
        assert browser.post("/api/seal", json=payload).status_code == 409
        assert vault.call_count == 2
    export = tmp_path / "audit.json"
    args = [str(export), "--public-key", config2["audit_key"], "--approval-key", DEMO_PIN]
    export.write_text(json.dumps(revoked))
    assert audit.main(args) == 0
    for key in ("phase", "scope", "reconciliation", "orders", "exchange", "delivered_cents"):
        changed = deepcopy(revoked)
        changed[key] = None
        export.write_text(json.dumps(changed))
        assert audit.main(args) == 1
    assert not audit.verify(revoked, public_key=config["audit_key"], approval_key=DEMO_PIN)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"action": "revoke"},
        {"action": "recover", "pool": "../"},
        {"action": "run", "pool": "a" * 32},
        {"action": "run", "cents": 100},
        {"action": "run", "ticket": {}},
        {"action": "run", "agent": "Snow"},
    ],
)
def test_race_inputs_never_allow_arbitrary_worker_arguments(payload, tmp_path):
    with client(tmp_path) as browser:
        assert browser.post("/api/race", json=payload).status_code == 422
        del browser.headers["X-SantaShield"]
        assert browser.post("/api/race", json=payload).status_code == 403
    assert not list(tmp_path.iterdir())


def test_child_environment_has_no_operator_keys(monkeypatch):
    for key in ("XAI_API_KEY", "OP_SERVICE_ACCOUNT_TOKEN", "OP_SESSION", "AUBRIC_API_KEY"):
        monkeypatch.setenv(key, "forbidden")

    def fake(command, **kwargs):
        assert "forbidden" not in kwargs["env"].values()
        assert "--no-env-file" in command and "--offline" in command
        assert "--python" in command and "3.14" in command
        assert not kwargs.get("shell")
        return race.subprocess.CompletedProcess(command, 0, stdout="5321")

    monkeypatch.setattr(race.subprocess, "run", fake)
    assert race._worker({"op": "bid"}) == 5321


def test_issuer_refuses_world_readable_seed(tmp_path):
    seed = tmp_path / "issuer.seed"
    seed.write_bytes(os.urandom(32))
    seed.chmod(0o644)
    with pytest.raises(RuntimeError):
        race.BudgetDemo(tmp_path)
