"""Exercise the launch checker with independent local signing and real file bytes."""

import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from santashield.verify import canonical
from scripts.verify_launch import main

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "campaign"
SETTINGS = {
    "platform": "meta",
    "market": "US",
    "destination": "https://example.com/a?x=1&y=2",
    "ad_account": "Example Café",
    "budget_cents": 1,
    "currency": "USD",
    "evaluation_id": "eval-42",
}
COPY = "Café on sale!\r\n".encode()


def signed(payload):
    key = Ed25519PrivateKey.generate()
    return {
        "payload": payload,
        "signature": key.sign(canonical(payload)).hex(),
        "public_key": key.public_key().public_bytes_raw().hex(),
    }


def arguments(receipt, directory, key):
    return [
        str(receipt),
        "--public-key",
        key,
        "--creative",
        str(directory / "creative.png"),
        "--copy",
        str(directory / "copy.txt"),
        "--settings",
        str(directory / "launch.json"),
    ]


@pytest.fixture
def launch(tmp_path):
    creative = b"\x89PNG\r\n\x1a\nfixture"
    (tmp_path / "copy.txt").write_bytes(COPY)
    (tmp_path / "creative.png").write_bytes(creative)
    (tmp_path / "launch.json").write_text(json.dumps(SETTINGS))
    manifest = signed(
        {
            **SETTINGS,
            "kind": "ad-clearance-v1",
            "verdict": "pass",
            "creative_sha256": hashlib.sha256(creative).hexdigest(),
            "copy_sha256": hashlib.sha256(COPY).hexdigest(),
            "signed_at": "2026-12-12T21:00:00Z",
        }
    )
    receipt = tmp_path / "manifest.json"
    receipt.write_text(json.dumps(manifest))
    return arguments(receipt, tmp_path, manifest["public_key"])


def test_bundled_settings_and_assets_match_the_bundled_approval(tmp_path):
    reference = json.loads((SAMPLE / "clearance.json").read_bytes())
    manifest = signed(
        {
            **reference["data"],
            **reference["approval"],
            "kind": "ad-clearance-v1",
            "signed_at": "2026-12-12T21:00:00Z",
        }
    )
    receipt = tmp_path / "manifest.json"
    receipt.write_text(json.dumps(manifest))
    assert main(arguments(receipt, SAMPLE, manifest["public_key"])) == 0


def test_launch_is_offline_even_when_the_environment_selects_live_services(
    launch, monkeypatch, capsys
):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected network or vault operation")

    monkeypatch.setenv("SANTASHIELD_ANALYST", "xai")
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    monkeypatch.setattr("socket.socket.connect", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)
    assert main(launch) == 0
    assert "PASS" in capsys.readouterr().out


def test_key_is_mandatory_and_cannot_come_from_a_replacement_manifest(launch):
    with pytest.raises(SystemExit) as exc:
        main([launch[0], *launch[3:]])
    assert exc.value.code == 2
    receipt = Path(launch[0])
    receipt.write_text(json.dumps(signed(json.loads(receipt.read_bytes())["payload"])))
    assert main(launch) == 1
    launch[2] = ""
    assert main(launch) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("platform", "Meta"),
        ("market", "us"),
        ("ad_account", "Example Cafe\u0301"),
        ("destination", "https://example.com/a?y=2&x=1"),
        ("budget_cents", 2),
        ("budget_cents", True),
        ("budget_cents", "1"),
        ("currency", "usd"),
        ("evaluation_id", "eval-43"),
    ],
)
def test_each_setting_must_match_exactly(launch, tmp_path, capsys, field, value):
    (tmp_path / "launch.json").write_text(json.dumps(SETTINGS | {field: value}))
    assert main(launch) == 1
    assert field in capsys.readouterr().err


@pytest.mark.parametrize(
    "change",
    [
        lambda raw: raw.replace('"budget_cents": 1', '"budget_cents": 1.0'),
        lambda raw: raw.replace('"budget_cents": 1', '"budget_cents": 10e-1'),
        lambda raw: raw.replace('"budget_cents": 1', '"budget_cents": NaN'),
        lambda raw: raw.replace('"market":', '"mark\\u0065t": "CA", "market":'),
        lambda raw: raw.replace('"market": "US",', ""),
        lambda raw: '{"other": "private",' + raw[1:],
        lambda raw: "[]",
    ],
)
def test_reject_missing_extra_ambiguous_or_noncanonical_settings(launch, tmp_path, change):
    path = tmp_path / "launch.json"
    path.write_text(change(path.read_text()))
    assert main(launch) == 1


@pytest.mark.parametrize(
    "change",
    [
        lambda raw: raw.replace('"budget_cents": 1', '"budget_cents": 2'),
        lambda raw: raw.replace('"market":', '"market": "CA", "market":'),
        lambda raw: raw.replace('"signature": "', '"signature": "00'),
        lambda raw: '{"unexpected": true,' + raw[1:],
        lambda raw: json.dumps(
            json.loads(raw) | {"public_key": json.loads(raw)["public_key"].upper()}
        ),
    ],
)
def test_reject_tampered_or_noncanonical_manifest(launch, change):
    receipt = Path(launch[0])
    receipt.write_text(change(receipt.read_text()))
    assert main(launch) == 1


@pytest.mark.parametrize(
    "raw",
    [
        COPY.replace(b"!", b"?"),
        COPY.replace(b"\r\n", b"\n"),
        COPY.rstrip(),
        COPY.replace("é".encode(), "e\u0301".encode()),
        b"\xef\xbb\xbf" + COPY,
        b"\xff",
        b"a" * 10_001,
    ],
)
def test_check_the_exact_copy_bytes(launch, tmp_path, raw):
    (tmp_path / "copy.txt").write_bytes(raw)
    assert main(launch) == 1


def test_report_only_reasons_for_changed_files_and_settings(launch, tmp_path, capsys):
    (tmp_path / "copy.txt").write_text("private ad copy")
    (tmp_path / "creative.png").write_bytes(b"private creative")
    (tmp_path / "launch.json").write_text(json.dumps(SETTINGS | {"ad_account": "private ID"}))
    assert main(launch) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "Creative" in output.err and "copy" in output.err and "ad_account" in output.err
    assert "private" not in output.err and str(tmp_path) not in output.err


@pytest.mark.parametrize("index", [0, 4, 6, 8])
def test_missing_inputs_are_blocked(launch, tmp_path, index):
    launch[index] = str(tmp_path / "missing")
    assert main(launch) == 1
