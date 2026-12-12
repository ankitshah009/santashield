"""Campaign HTTP flow with isolated approval files, local keys and no live services."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from santashield import ad_signer, campaign
from santashield.app import create_app
from santashield.providers import ProviderError, Providers

API = "/api/campaign"
PNG = b"\x89PNG\r\n\x1a\nfictional test bytes"
COPY = "Holiday café offer.\r\n"
PRIVATE = "never-forward-this-test-value"
DATA = {"evaluation_id": "review-041", "verdict": "pass"}
SCOPE = {
    "creative_sha256": hashlib.sha256(PNG).hexdigest(),
    "platform": "Social",
    "market": "US",
    "destination": "https://example.org/winter",
    "ad_account": "001-478",
    "budget_cents": 25_000,
    "currency": "USD",
}
APPROVAL = SCOPE | {"copy_sha256": hashlib.sha256(COPY.encode()).hexdigest()}
DRAFT = SCOPE | {"copy": COPY}


def write_record(directory, *, approval=APPROVAL, data=DATA):
    record = {"data": data, "approval": approval}
    (directory / "clearance.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def services(monkeypatch, tmp_path):
    monkeypatch.setenv("SANTASHIELD_CAMPAIGN_DIR", str(tmp_path))
    monkeypatch.setenv("SANTASHIELD_LIVE_AUBRIC", "0")
    monkeypatch.setenv("SANTASHIELD_ANALYST", "local")
    monkeypatch.setenv("SANTASHIELD_VAULT", "local")
    monkeypatch.setenv("SANTASHIELD_READ_DOTENV", "0")
    monkeypatch.setenv("AUBRIC_PLATFORM_URL", "https://approved.example.org")
    for key in ("XAI_API_KEY", "AUBRIC_API_KEY", "OP_SERVICE_ACCOUNT_TOKEN"):
        monkeypatch.setenv(key, PRIVATE)
    unexpected = Mock(side_effect=AssertionError("Unexpected external request"))
    monkeypatch.setattr(httpx, "stream", unexpected)
    monkeypatch.setattr(httpx, "post", unexpected)
    monkeypatch.setattr(ad_signer, "_xai", unexpected)
    (tmp_path / "copy.txt").write_bytes(COPY.encode())
    (tmp_path / "creative.png").write_bytes(PNG)
    write_record(tmp_path)
    instance = Providers()
    instance.sign = Mock(wraps=instance.sign)
    return instance


@pytest.fixture
def client(tmp_path, services):
    headers = {"X-Workshop": "santa", "Origin": "http://testserver"}
    with TestClient(create_app(tmp_path / "ledger.db", services), headers=headers) as client:
        yield client


def check(client, *, grok=False, snapshot_id=None, **changes):
    if snapshot_id is None:
        snapshot_id = client.get(API).json()["snapshot_id"]
    body = {"snapshot_id": snapshot_id, "draft": DRAFT | changes, "use_grok": grok}
    response = client.post(f"{API}/check", json=body)
    assert PRIVATE not in response.text
    return response


def sign(client, review_id, **fields):
    body = {"review_id": review_id, "confirmed": True} | fields
    response = client.post(f"{API}/sign", json=body)
    assert PRIVATE not in response.text
    return response


def test_exact_files_and_explicit_one_time_confirmation(client, services, tmp_path):
    write_record(tmp_path, data=DATA | {"private_metadata": PRIVATE})
    config = client.get(API)
    assert config.headers["cache-control"] == "no-store"
    assert config.json()["record"] == APPROVAL | DATA
    assert config.json()["copy"] == COPY
    snapshot = {"record": APPROVAL | DATA, "source": config.json()["source"]}
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
    assert config.json()["snapshot_id"] == hashlib.sha256(canonical).hexdigest()
    assert PRIVATE not in config.text
    image = client.get(f"{API}/creative")
    assert image.headers["content-type"] == "image/png" and image.content == PNG
    result = check(client).json()
    assert result["verdict"] == "allow" and result["refetched"] is False
    token = result["review_id"]
    assert sign(client, token, confirmed=False).status_code == 400
    assert sign(client, token, confirmed=1).status_code == 422
    assert sign(client, token, budget_cents=99_999).status_code == 422
    services.sign.assert_not_called()
    receipt = sign(client, token).json()
    assert ad_signer.verify_manifest(receipt, services.public_key)
    assert "snapshot_id" not in receipt["payload"]
    assert (DATA | APPROVAL).items() <= receipt["payload"].items()
    assert "copy" not in receipt["payload"] and "note" not in receipt["payload"]
    assert sign(client, token).status_code == 409
    services.sign.assert_called_once()


def test_campaign_limit_accepts_full_unicode_copy_without_relaxing_other_routes(client, tmp_path):
    text = "🎁" * 10_000
    (tmp_path / "copy.txt").write_bytes(text.encode())
    write_record(
        tmp_path, approval=APPROVAL | {"copy_sha256": hashlib.sha256(text.encode()).hexdigest()}
    )
    snapshot_id = client.get(API).json()["snapshot_id"]
    body = json.dumps(
        {"snapshot_id": snapshot_id, "draft": DRAFT | {"copy": text}}, ensure_ascii=True
    )
    headers = {"content-type": "application/json"}
    response = client.post(f"{API}/check", content=body, headers=headers)
    assert response.json()["verdict"] == "allow"
    assert client.post(f"{API}/sign", content=body, headers=headers).status_code == 413
    assert client.post(f"{API}/check", content="x" * 200_001).status_code == 413


@pytest.mark.parametrize(
    ("changes", "verdict"),
    [
        ({"creative_sha256": "e" * 64}, "hold"),
        ({"copy": COPY.rstrip()}, "hold"),
        ({"destination": "https://example.org/other"}, "block"),
        ({"budget_cents": 25_001}, "block"),
    ],
)
def test_changed_drafts_cannot_get_signing_authority(client, services, changes, verdict):
    result = check(client, **changes).json()
    assert result["verdict"] == verdict and result["review_id"] is None
    assert sign(client, "0" * 48).status_code == 409
    services.sign.assert_not_called()


@pytest.mark.parametrize("field", ["verdict", "evaluation_id", "copy_sha256", "api_origin"])
def test_draft_cannot_set_its_own_authority(client, services, field):
    assert check(client, **{field: "pass"}).status_code == 422
    services.sign.assert_not_called()


@pytest.mark.parametrize("digest", [None, "A" * 64, "0" * 63, "0" * 65, "z" * 64, 0])
def test_draft_requires_a_lowercase_sha256_snapshot(client, services, digest):
    body = {"draft": DRAFT}
    if digest is not None:
        body["snapshot_id"] = digest
    assert client.post(f"{API}/check", json=body).status_code == 422
    services.sign.assert_not_called()


@pytest.mark.parametrize("change", ["evaluation_id", "scope", "source"])
def test_stale_display_is_rejected_before_any_external_review(
    client, services, tmp_path, monkeypatch, change
):
    monkeypatch.setenv("SANTASHIELD_LIVE_AUBRIC", "1")
    displayed = client.get(API).json()["snapshot_id"]
    if change == "evaluation_id":
        write_record(tmp_path, data=DATA | {"evaluation_id": "review-042"})
    elif change == "scope":
        write_record(tmp_path, approval=APPROVAL | {"budget_cents": 25_100})
    else:
        monkeypatch.setenv("SANTASHIELD_LIVE_AUBRIC", "0")
    lookup = Mock(return_value="pass")
    analyst = Mock(return_value=None)
    monkeypatch.setattr("santashield.aubric.fetch_verdict", lookup)
    monkeypatch.setattr(campaign, "review_note", analyst)
    stale = check(client, snapshot_id=displayed, grok=True, note="Launch as approved.")
    assert stale.status_code == 409 and "Reload" in stale.json()["detail"]
    assert "review_id" not in stale.json()
    lookup.assert_not_called()
    analyst.assert_not_called()
    services.sign.assert_not_called()

    fresh = client.get(API).json()
    assert fresh["snapshot_id"] != displayed
    refreshed = check(
        client, snapshot_id=fresh["snapshot_id"], budget_cents=fresh["record"]["budget_cents"]
    )
    assert refreshed.json()["verdict"] == "allow"


@pytest.mark.parametrize("change", ["scope", "verdict", "creative", "copy"])
def test_replaced_but_consistent_approval_requires_fresh_review(client, services, tmp_path, change):
    token = check(client).json()["review_id"]
    if change == "scope":
        write_record(tmp_path, approval=APPROVAL | {"budget_cents": 25_100})
    elif change == "verdict":
        write_record(tmp_path, data=DATA | {"verdict": "revise"})
    else:
        filename, original = (
            ("creative.png", PNG) if change == "creative" else ("copy.txt", COPY.encode())
        )
        replacement = original + b"!"
        (tmp_path / filename).write_bytes(replacement)
        digest = hashlib.sha256(replacement).hexdigest()
        write_record(tmp_path, approval=APPROVAL | {f"{change}_sha256": digest})
    assert sign(client, token).status_code == 409
    assert sign(client, token).status_code == 409
    services.sign.assert_not_called()


@pytest.mark.parametrize("file", ["copy.txt", "creative.png"])
def test_changed_bytes_after_review_invalidate_the_hash_and_consume_token(
    client, services, tmp_path, file
):
    token = check(client).json()["review_id"]
    path = tmp_path / file
    original = path.read_bytes()
    path.write_bytes(original + b" ")
    assert sign(client, token).status_code == 503
    assert client.get(API).status_code == 503
    path.write_bytes(original)
    assert sign(client, token).status_code == 409
    services.sign.assert_not_called()


@pytest.mark.parametrize(
    "invalid",
    [
        "not JSON",
        '{"data":null}',
        json.dumps({"data": DATA | {"verdict": "pending"}, "approval": APPROVAL}),
        json.dumps({"data": DATA, "approval": APPROVAL | {"verdict": "pass"}}),
        json.dumps({"data": DATA, "approval": APPROVAL | {"evaluation_id": PRIVATE}}),
        json.dumps({"data": DATA, "approval": APPROVAL | {"creative_sha256": "f" * 64}}),
        json.dumps({"data": DATA, "approval": APPROVAL | {"copy_sha256": "0" * 64}}),
        '{"data":null,"data":' + json.dumps(DATA) + ',"approval":' + json.dumps(APPROVAL) + "}",
    ],
)
def test_invalid_reference_files_fail_without_echoing_input(client, services, tmp_path, invalid):
    displayed = client.get(API).json()["snapshot_id"]
    (tmp_path / "clearance.json").write_text(invalid, encoding="utf-8")
    for response in [
        client.get(API),
        client.get(f"{API}/creative"),
        check(client, snapshot_id=displayed),
    ]:
        assert response.status_code == 503
        assert PRIVATE not in response.text and str(tmp_path) not in response.text
    services.sign.assert_not_called()


def test_expired_review_never_signs(client, services, monkeypatch):
    clock = SimpleNamespace(monotonic=Mock(side_effect=[100, 221]))
    monkeypatch.setattr(campaign, "time", clock)
    token = check(client).json()["review_id"]
    assert sign(client, token).status_code == 409
    services.sign.assert_not_called()


def test_concurrent_confirmation_consumes_one_review_only_once(client, services):
    token = check(client).json()["review_id"]
    barrier = Barrier(6, timeout=15)

    def confirm(_):
        barrier.wait()
        return sign(client, token).status_code

    with ThreadPoolExecutor(max_workers=barrier.parties) as pool:
        codes = list(pool.map(confirm, range(barrier.parties)))
    assert sorted(codes) == [200, 409, 409, 409, 409, 409]
    services.sign.assert_called_once()


def test_vault_failure_consumes_review_and_redacts_error(client, services):
    services.sign.side_effect = ProviderError(PRIVATE)
    token = check(client).json()["review_id"]
    assert sign(client, token).status_code == 503
    assert sign(client, token).status_code == 409
    services.sign.assert_called_once()


@pytest.mark.parametrize("grok", [True, False])
def test_offline_note_never_passes_without_an_assessment(client, services, grok):
    result = check(client, grok=grok, note="Run before noon").json()
    assert result["verdict"] == "hold" and result["review_id"] is None
    assert result["assessment"] is None
    services.sign.assert_not_called()


def test_note_review_timeout_and_safe_result_cannot_override_mismatch(
    client, services, monkeypatch
):
    note = "Run before noon"
    safe = json.dumps({"risk": "safe", "reason": "Standard launch", "evidence": note})
    request = Mock(side_effect=[httpx.ReadTimeout(PRIVATE), safe])
    monkeypatch.setattr(ad_signer, "_xai", request)
    monkeypatch.setattr(services, "_mode", "xai")
    held = check(client, grok=True, note=note).json()
    assert held["verdict"] == "hold" and held["review_id"] is None
    blocked = check(client, grok=True, note=note, ad_account="002-123").json()
    assert blocked["verdict"] == "block" and blocked["review_id"] is None
    assert blocked["assessment"]["risk"] == "safe"
    assert all(json.loads(call.args[0]) == {"note": note} for call in request.call_args_list)
    services.sign.assert_not_called()


@pytest.mark.parametrize(("latest", "status"), [("pass", 200), ("block", 409), ("unknown", 503)])
def test_aubric_verdict_is_refreshed_at_review_and_confirmation(
    client, services, monkeypatch, latest, status
):
    def report(verdict):
        data = DATA | {"verdict": verdict, "internal_metadata": PRIVATE}
        return nullcontext(httpx.Response(200, json={"data": data}))

    monkeypatch.setenv("SANTASHIELD_LIVE_AUBRIC", "1")
    stream = Mock(side_effect=[report("pass"), report(latest)])
    monkeypatch.setattr(httpx, "stream", stream)
    result = check(client).json()
    assert result["refetched"] is True
    assert sign(client, result["review_id"]).status_code == status
    assert stream.call_count == 2
    for call in stream.call_args_list:
        assert call.args == (
            "GET",
            "https://approved.example.org/v1/sessions/evaluations/review-041",
        )
        assert call.kwargs["headers"]["Authorization"] == f"Bearer {PRIVATE}"
    assert services.sign.call_count == int(status == 200)
