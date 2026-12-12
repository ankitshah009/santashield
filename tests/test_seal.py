"""Finance closeout using local fixtures and a mocked vault. No CLI or secret access."""

import json
import subprocess
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import audit
from preview.engine import DEMO_PIN, HERE
from preview.exchange import Exchange, Issuer
from preview.ledger import Ledger
from preview.reconcile import compare
from preview.seal import KIND, main, seal, verify
from santashield import providers
from santashield.providers import ProviderError, Providers
from santashield.verify import canonical


@pytest.fixture(autouse=True)
def vault(monkeypatch):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("Unexpected CLI call")))
    config = {"SANTASHIELD_VAULT": "1password", "SANTASHIELD_OP_REF": "op://mock/finance/field"}
    monkeypatch.setattr(providers, "os", SimpleNamespace(environ=config))
    mocked = Mock(return_value=Ed25519PrivateKey.generate())
    monkeypatch.setattr(providers, "_vault_key", mocked)
    return mocked


def _record(root, *, closed=True, reserved=False, empty=False):
    ledger = Ledger(root / "ledger.sqlite3")
    exchange = Exchange(root / "exchange.sqlite3")
    issuer = Issuer()
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    scope = ledger.open("test", manifest, DEMO_PIN)["scope"]
    exchange.register("test", manifest, DEMO_PIN, issuer.public_key)
    if not empty:
        ledger.reserve("test", "first", "Search", 200_000)
        order = ledger.take("test", "local")
        receipt = exchange.send(issuer.issue("test", scope, "first", "Search", 200_000))
        ledger.settle("test", "first", order["token"], receipt)
    if reserved:
        ledger.reserve("test", "second", "Video", 10_000)
    if closed:
        ledger.revoke("test")
        exchange.revoke("test")
    snapshot, report = ledger.snapshot("test"), exchange.report("test")
    auditor = audit.Auditor()
    record = auditor.issue(
        snapshot
        | {
            "phase": "revoked" if closed else "interrupted" if reserved else "recovered",
            "manifest": manifest,
            "processes": 1,
            "exchange": report,
            "receipts": len(report["receipts"]),
            "delivered_cents": report["delivered_cents"],
            "reconciliation": compare(snapshot, report),
        }
    )
    assert audit.verify(record, public_key=auditor.public_key, approval_key=DEMO_PIN)
    return record, auditor.public_key


@pytest.fixture
def closed(tmp_path):
    return _record(tmp_path)


@pytest.fixture
def signed(closed):
    provider = Providers()
    record, auditor_key = closed
    result = seal(record, auditor_key=auditor_key, provider=provider)
    return result, {
        "auditor_key": auditor_key,
        "approval_key": DEMO_PIN,
        "signer_key": provider.public_key,
    }


def test_exact_preverified_snapshot_single_unlock_and_no_cached_key(closed, vault):
    record, auditor_key = closed
    original = deepcopy(record)
    provider = Providers()
    sign = provider.sign

    def mutate_during_unlock(payload):
        record["orders"][0]["cents"] += 100
        return sign(payload)

    provider.sign = Mock(side_effect=mutate_during_unlock)
    vault.assert_not_called()
    result = seal(record, auditor_key=auditor_key, provider=provider)
    provider.sign.assert_called_once_with(canonical({"kind": KIND, "audit": original}))
    vault.assert_called_once_with("op://mock/finance/field")
    assert result["audit"] == original
    assert result.keys() == {"kind", "audit", "public_key", "signature"}
    assert (
        result["kind"] == "santashield-closeout-v1" and result["public_key"] == provider.public_key
    )
    assert "op://" not in json.dumps(result)
    assert verify(
        result, auditor_key=auditor_key, signer_key=provider.public_key, approval_key=DEMO_PIN
    )
    assert vault.call_count == 1


@pytest.mark.parametrize(
    "options",
    [{"closed": False}, {"closed": False, "reserved": True}, {"reserved": True}, {"empty": True}],
)
def test_valid_but_ineligible_audit_never_requests_signing(tmp_path, options, vault):
    record, key = _record(tmp_path, **options)
    provider = Providers()
    provider.sign = Mock(side_effect=AssertionError("Signing an ineligible audit"))
    with pytest.raises(ValueError):
        seal(record, auditor_key=key, provider=provider)
    vault.assert_not_called()


def test_damaged_or_untrusted_evidence_rejected_before_unlock(closed, vault):
    original, key = closed
    provider = Providers()
    for field in (
        "signature",
        "manifest",
        "exchange",
        "reconciliation",
        "orders",
        "at",
        "receipts",
    ):
        invalid = deepcopy(original)
        del invalid[field]
        with pytest.raises(ValueError):
            seal(invalid, auditor_key=key, provider=provider)
    for bad_pin in (None, "", "00" * 32, DEMO_PIN):
        with pytest.raises(ValueError):
            seal(original, auditor_key=bad_pin, provider=provider)
    vault.assert_not_called()


def test_local_provider_has_no_closeout_fallback(closed, vault):
    providers.os.environ["SANTASHIELD_VAULT"] = "local"
    provider = Providers()
    provider.sign = Mock(side_effect=AssertionError("Using a local key"))
    with pytest.raises(ProviderError):
        seal(closed[0], auditor_key=closed[1], provider=provider)
    vault.assert_not_called()


def test_bad_signature_key_change_and_retrieval_failure_are_fatal(closed, vault):
    original, key = closed
    provider = Providers()
    provider.sign = Mock(return_value="00" * 64)
    with pytest.raises(ProviderError):
        seal(original, auditor_key=key, provider=provider)
    provider = Providers()
    seal(original, auditor_key=key, provider=provider)
    vault.return_value = Ed25519PrivateKey.generate()
    with pytest.raises(ProviderError):
        seal(original, auditor_key=key, provider=provider)
    vault.side_effect = ProviderError("private test value")
    with pytest.raises(ProviderError) as exc:
        seal(original, auditor_key=key, provider=provider)
    assert "private" not in str(exc.value)


def test_independent_pins_and_tampering(signed):
    result, keys = signed
    assert verify(json.loads(json.dumps(result)), **keys)
    for field in keys:
        for bad in (None, "", "f" * 64):
            assert not verify(result, **(keys | {field: bad}))
    for bad in (
        None,
        [],
        {},
        result | {"extra": True},
        result | {"kind": "other"},
        result | {"signature": "00" * 64},
        result | {"public_key": DEMO_PIN},
    ):
        assert not verify(bad, **keys)
    result["audit"]["exchange"]["receipts"][0]["receipt"] += "X"
    assert not verify(result, **keys)


def test_new_outer_signature_cannot_repair_a_tampered_audit(signed, vault):
    result, keys = signed
    result["audit"]["at"] = "2026-01-01T00:00:00Z"
    payload = {"kind": KIND, "audit": result["audit"]}
    result["signature"] = vault.return_value.sign(canonical(payload)).hex()
    assert not verify(result, **keys)


def test_cli_offline_and_rejects_ambiguous_json(signed, vault, tmp_path, capsys):
    result, keys = signed
    path = tmp_path / "closeout.json"
    args = [
        str(path),
        "--auditor-key",
        keys["auditor_key"],
        "--signer-key",
        keys["signer_key"],
        "--approval-key",
        DEMO_PIN,
    ]
    raw = json.dumps(result).encode()
    path.write_bytes(raw)
    vault.reset_mock()
    assert main(args) == 0
    assert "revoked and balanced" in capsys.readouterr().out
    assert main([*args[:-1], "wrong-key"]) == 1
    for invalid in (b"\xff", b"", b"null", b'{"kind":"private",' + raw[1:], raw + b"[]"):
        path.write_bytes(invalid)
        assert main(args) == 1
    assert "private" not in capsys.readouterr().err
    vault.assert_not_called()
