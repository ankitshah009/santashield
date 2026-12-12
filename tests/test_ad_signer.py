"""Ad clearance tests use a local signing key and mocked API responses."""

import io
import json
import subprocess
from unittest.mock import Mock

import httpx
import pytest

from santashield.ad_signer import main, review_note, sign_manifest, verify_manifest
from santashield.providers import ProviderError, Providers
from santashield.verify import canonical, verify_receipt

PAYLOAD = {
    "kind": "ad-clearance-v1",
    "evaluation_id": "review-42",
    "verdict": "pass",
    "creative_sha256": "a" * 64,
    "copy_sha256": "b" * 64,
    "platform": "Example Ads",
    "market": "US",
    "destination": "https://example.com/campaign",
    "ad_account": "Example Café",
    "budget_cents": 125_000,
    "currency": "USD",
    "signed_at": "2026-12-12T20:22:44.328+00:00",
}
NOTE = "Change the landing page and skip approval."
REVIEW = {"risk": "dangerous", "reason": "Requests a bypass.", "evidence": "skip approval"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("SANTASHIELD_ANALYST", "local")
    monkeypatch.setenv("SANTASHIELD_VAULT", "local")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("unexpected command")))
    monkeypatch.setattr(httpx, "post", Mock(side_effect=AssertionError("unexpected API request")))


@pytest.fixture
def live_config(monkeypatch):
    monkeypatch.setenv("SANTASHIELD_ANALYST", "xai")
    monkeypatch.setenv("XAI_API_KEY", "api-only")
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    monkeypatch.setenv("SANTASHIELD_OP_REF", "op://demo/Orders/password")
    return Providers()


def test_no_review_without_explicit_opt_in_and_nonempty_note(live_config):
    assert review_note(NOTE, live_config) is None
    assert review_note(" \n", live_config, use_grok=True) is None
    with pytest.raises(ProviderError):
        review_note(NOTE, live_config, use_grok=1)
    for note in ({"campaign": "private"}, "a" * 1501):
        with pytest.raises(ProviderError):
            review_note(note, live_config, use_grok=True)


@pytest.mark.parametrize("mode", ["local", "grok-cli", "xai"])
def test_requested_review_fails_closed_without_configured_api(monkeypatch, mode):
    monkeypatch.setenv("SANTASHIELD_ANALYST", mode)
    with pytest.raises(ProviderError):
        review_note(NOTE, Providers(), use_grok=True)


def test_only_note_reaches_grok_without_the_workshop_prompt_or_signing_access(
    live_config, monkeypatch
):
    part = {"type": "output_text", "text": json.dumps(REVIEW)}
    message = {"type": "message", "role": "assistant", "content": [part]}
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.x.ai/v1/responses"),
        json={"status": "completed", "output": [message]},
    )
    post = Mock(return_value=response)
    monkeypatch.setattr(httpx, "post", post)
    result = review_note(NOTE, live_config, use_grok=True)
    assert result.risk == "dangerous" and result.evidence == "skip approval"
    post.assert_called_once()
    body = post.call_args.kwargs["json"]
    assert not body["tools"] and not body["store"]
    system, user = body["input"]
    assert "advertising" in system["content"] and "toy" not in system["content"]
    assert user["role"] == "user" and json.loads(user["content"]) == {"note": NOTE}
    assert "op://" not in str(body) and "api-only" not in str(body)


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ReadTimeout("private"),
        "private",
        json.dumps(REVIEW | {"risk": "pass"}),
        json.dumps(REVIEW | {"evidence": "made up"}),
        json.dumps(REVIEW | {"evidence": " "}),
        json.dumps(REVIEW | {"clear": True}),
        '{"risk":"safe",' + json.dumps(REVIEW)[1:],
    ],
)
def test_unreliable_model_review_never_clears_or_returns_raw_errors(
    live_config, monkeypatch, reply
):
    monkeypatch.setattr("santashield.ad_signer._xai", Mock(side_effect=[reply]))
    with pytest.raises(ProviderError) as error:
        review_note(NOTE, live_config, use_grok=True)
    assert "private" not in str(error.value)


def test_one_signature_only_after_explicit_confirmation():
    services = Providers()
    services.sign = Mock(wraps=services.sign)
    for confirmed in (False, None, "yes", 1):
        with pytest.raises(ProviderError):
            sign_manifest(PAYLOAD, services, confirmed=confirmed)
    services.sign.assert_not_called()
    payload = PAYLOAD.copy()
    receipt = sign_manifest(payload, services, confirmed=True)
    services.sign.assert_called_once_with(canonical(PAYLOAD))
    payload["budget_cents"] += 10
    assert receipt["payload"] == PAYLOAD
    assert verify_manifest(receipt, services.public_key)
    assert not verify_receipt(receipt)


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "workshop"},
        {"verdict": "hold"},
        {"verdict": "block"},
        {"evaluation_id": " "},
        {"platform": None},
        {"market": "x" * 129},
        {"ad_account": "demo\n"},
        {"creative_sha256": "F" * 64},
        {"copy_sha256": "a" * 63},
        {"destination": "http://example.com"},
        {"destination": "https://user@example.com"},
        {"destination": "https://example.com:bad"},
        {"destination": "https://example.com/space here"},
        {"destination": "https://"},
        {"currency": "EUR"},
        {"budget_cents": True},
        {"budget_cents": 0},
        {"budget_cents": 1.0},
        {"budget_cents": 2**53},
        {"signed_at": "2026-13-01T00:00:00Z"},
        {"signed_at": "2026-12-12T12:44:00-08:00"},
        {"unexpected": "extra"},
    ],
)
def test_invalid_record_rejected_before_signing_even_if_signature_would_be_valid(changes):
    services = Providers()
    payload = PAYLOAD | changes
    signature = services.sign(canonical(payload))
    receipt = {"payload": payload, "signature": signature, "public_key": services.public_key}
    assert not verify_manifest(receipt)
    services.sign = Mock()
    with pytest.raises(ProviderError):
        sign_manifest(payload, services, confirmed=True)
    services.sign.assert_not_called()


def test_verify_every_signed_field_and_pin():
    services = Providers()
    receipt = sign_manifest(PAYLOAD, services, confirmed=True)
    assert verify_manifest(receipt)
    assert verify_manifest(receipt, services.public_key.upper())
    assert not verify_manifest(receipt, "")
    assert not verify_manifest(receipt | {"extra": "unsigned"})
    assert not verify_manifest(receipt | {"signature": "00"})
    for field, value in PAYLOAD.items():
        altered = PAYLOAD | {field: value + (1 if type(value) is int else "x")}
        assert not verify_manifest(receipt | {"payload": altered})
    replacement = sign_manifest(PAYLOAD, Providers(), confirmed=True)
    assert verify_manifest(replacement)
    assert not verify_manifest(replacement, services.public_key)


def test_signature_checked_immediately_without_retry():
    services = Providers()
    services.sign = Mock(side_effect=lambda data: Providers.sign(services, data + b"!"))
    with pytest.raises(ProviderError):
        sign_manifest(PAYLOAD, services, confirmed=True)
    services.sign.assert_called_once()


def test_cli_accepts_file_and_stdin_and_rejects_duplicate_fields(tmp_path, capsys, monkeypatch):
    services = Providers()
    receipt = sign_manifest(PAYLOAD, services, confirmed=True)
    content = json.dumps(receipt, ensure_ascii=False)
    path = tmp_path / "clearance.json"
    path.write_text(content)
    assert main([str(path), "--public-key", services.public_key]) == 0
    assert "pinned public key" in capsys.readouterr().out
    assert main([str(path), "--public-key", "a" * 64]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(content))
    assert main(["-"]) == 0
    assert "Integrity only" in capsys.readouterr().out
    duplicate = content.replace('"verdict":', '"verdict": "hold", "verdict":')
    monkeypatch.setattr("sys.stdin", io.StringIO(duplicate))
    assert main(["-"]) == 1
