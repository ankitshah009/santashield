import io
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from santashield.verify import canonical, main, verify_receipt

PAYLOAD = {
    "session_id": "workshop-session",
    "shipment": "toy-shipment",
    "supplier": "Jól Toys",
    "account": "supplier-01",
    "quantity": 100,
    "amount_cents": 50_000,
    "signed_at": "2026-12-12T17:00:00Z",
}


def signed(**changes):
    key = Ed25519PrivateKey.generate()
    payload = PAYLOAD | changes
    return {
        "payload": payload,
        "signature": key.sign(canonical(payload)).hex(),
        "public_key": key.public_key().public_bytes_raw().hex(),
    }


def test_canonical_format_is_exact_and_order_independent():
    assert canonical({"z": 1, "a": "á"}) == b'{"a":"\\u00e1","z":1}'
    receipt = signed()
    receipt["payload"] = dict(reversed(list(receipt["payload"].items())))
    assert verify_receipt(receipt, receipt["public_key"].upper())


@pytest.mark.parametrize("field", list(PAYLOAD))
def test_every_payload_field_is_signed(field):
    receipt = signed()
    receipt["payload"][field] += 1 if type(PAYLOAD[field]) is int else "!"
    assert not verify_receipt(receipt)


@pytest.mark.parametrize(
    "changes",
    [
        {"shipment": ""},
        {"quantity": True},
        {"quantity": 0},
        {"amount_cents": 500.0},
        {"amount_cents": -1},
        {"supplier": None},
        {"unknown": "unsigned claim"},
    ],
)
def test_rejects_even_signed_malformed_payloads(changes):
    assert not verify_receipt(signed(**changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"signature": "a" * 126},
        {"signature": "x" * 128},
        {"public_key": " " * 64},
        {"public_key": None},
        {"payload": None},
        {"unsigned": True},
    ],
)
def test_malformed_envelopes_fail_closed(changes):
    assert not verify_receipt(signed() | changes)


def test_pinning_detects_replacement_of_both_key_and_signature():
    expected_key = signed()["public_key"]
    replacement = signed(account="replacement")
    assert verify_receipt(replacement)
    assert not verify_receipt(replacement, expected_key)
    assert not verify_receipt(replacement, "")


def test_file_cli_distinguishes_integrity_from_key_pinning(tmp_path, capsys):
    receipt = signed()
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
    assert main([str(path)]) == 0
    assert "Integrity only" in capsys.readouterr().out
    assert main([str(path), "--public-key", receipt["public_key"]]) == 0
    assert "pinned public key" in capsys.readouterr().out
    assert main([str(path), "--public-key", signed()["public_key"]]) == 1
    assert "Invalid receipt" in capsys.readouterr().err


def test_stdin_rejects_duplicate_json_fields_before_verification(monkeypatch):
    raw = json.dumps(signed())
    monkeypatch.setattr("sys.stdin", io.StringIO(raw))
    assert main(["-"]) == 0
    ambiguous = raw.replace('"quantity": 100', '"quantity": 999, "quantity": 100')
    monkeypatch.setattr("sys.stdin", io.StringIO(ambiguous))
    assert main(["-"]) == 1


def test_offline_html_verifies_its_input_and_escapes_signed_html():
    from scripts.export_proof import export

    receipt = signed(supplier="</script><span>test</span>")
    page = export(receipt)
    assert page.count("</script>") == 1
    assert receipt["signature"] in page
    assert "RECEIPT_DATA" not in page
    receipt["payload"]["account"] = "different"
    with pytest.raises(ValueError, match="valid signed receipt"):
        export(receipt)
