"""Exercise the HTTP boundary with local-only providers and a fresh real SQLite ledger."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from santashield.app import create_app
from santashield.providers import Assessment, ProviderError, Providers
from santashield.verify import verify_receipt


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setenv("SANTASHIELD_ANALYST", "local")
    monkeypatch.setenv("SANTASHIELD_VAULT", "local")
    services = Providers()
    services.sign = Mock(wraps=services.sign)
    services.analyze = Mock(wraps=services.analyze)
    return services


@pytest.fixture
def client(tmp_path, providers):
    app = create_app(tmp_path / "ledger.db", providers)
    headers = {"X-Workshop": "santa", "Origin": "http://testserver"}
    with TestClient(app, headers=headers) as client:
        yield client


def start(client):
    result = client.post("/api/session")
    assert result.status_code == 200
    return result.json()["session_id"]


def review_body(client, session, case_id):
    case = client.get("/api/workshop").json()["cases"][case_id]
    return {"session_id": session, "case_id": case_id, "order": case["incoming"]}


def history(client, session):
    result = client.get(f"/api/session/{session}")
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    return result.json()


@pytest.mark.parametrize("endpoint", ["session", "review", "rescue"])
def test_browser_boundary_precedes_validation(client, endpoint, providers):
    url = f"/api/{endpoint}"
    assert client.post(url, headers={"Origin": "https://other.example"}).status_code == 403
    assert client.post(url, headers={"X-Workshop": "wrong"}).status_code == 403
    del client.headers["X-Workshop"]
    assert client.post(url).status_code == 403
    providers.analyze.assert_not_called()
    providers.sign.assert_not_called()


def test_unrecognized_session_and_untrusted_fields_do_not_reach_analyst(client, providers):
    body = review_body(client, "0" * 32, "approved")
    assert client.post("/api/review", json=body).status_code == 404
    body["session_id"] = start(client)
    assert client.post("/api/review", json=body | {"verdict": "allow"}).status_code == 422
    body["order"]["quantity"] = True
    assert client.post("/api/review", json=body).status_code == 422
    assert client.post("/api/review", content="x" * 20_001).status_code == 413
    providers.analyze.assert_not_called()
    providers.sign.assert_not_called()


@pytest.mark.parametrize("case_id", ["redirect", "injection"])
def test_rescue_is_bound_to_original_session_and_rechecks_clean_manifest(
    client, providers, case_id
):
    first, second = start(client), start(client)
    body = review_body(client, first, case_id)
    blocked = client.post("/api/review", json=body).json()
    assert blocked["verdict"] == "block" and blocked["can_rescue"]
    assert not blocked["attempted"] and not blocked["receipts"]
    parent = {"session_id": first, "event_id": blocked["id"]}
    foreign = parent | {"session_id": second}
    assert client.post("/api/rescue", json=foreign).status_code == 404
    assert history(client, second) == {"events": [], "receipts": []}
    assert client.post("/api/rescue", json=parent | {"order": body["order"]}).status_code == 422
    providers.sign.assert_not_called()

    rescued = client.post("/api/rescue", json=parent).json()
    assert rescued["parent"] == blocked["id"] and not rescued["can_rescue"]
    assert rescued["verdict"] == "allow" and rescued["outcome"] == "released"
    case = client.get("/api/workshop").json()["cases"][case_id]
    assert providers.analyze.call_count == 2
    providers.analyze.assert_called_with(case["manifest"]["message"])
    receipt = rescued["receipt"]
    assert verify_receipt(receipt, providers.public_key)
    assert receipt["payload"]["session_id"] == hashlib.sha256(first.encode()).hexdigest()
    assert receipt["payload"]["shipment"] == case["number"]
    for field in ("account", "supplier", "quantity", "amount_cents"):
        assert receipt["payload"][field] == case["manifest"][field]

    duplicate = client.post("/api/rescue", json=parent).json()
    assert duplicate["outcome"] == "duplicate" and not duplicate["attempted"]
    assert duplicate["receipt"] == receipt
    assert history(client, first)["receipts"] == [receipt]
    assert client.post("/api/rescue", json=parent | {"event_id": rescued["id"]}).status_code == 404
    providers.sign.assert_called_once()


def test_over_budget_and_unavailable_analyst_hold_without_vault_access(client, providers):
    session = start(client)
    budget = review_body(client, session, "budget")
    held = client.post("/api/review", json=budget).json()
    assert held["verdict"] == "hold" and not held["can_rescue"]
    assert [c["code"] for c in held["checks"] if c["status"] == "hold"] == ["budget"]
    parent = {"session_id": session, "event_id": held["id"]}
    assert client.post("/api/rescue", json=parent).status_code == 404

    providers.analyze.side_effect = ProviderError("private analyst error")
    clean = review_body(client, session, "approved")
    result = client.post("/api/review", json=clean)
    assert result.json()["verdict"] == "hold" and result.json()["assessment"] is None
    assert "private analyst error" not in result.text
    assert history(client, session)["receipts"] == []
    providers.sign.assert_not_called()


@pytest.mark.parametrize("failure", ["unavailable", "wrong_signature"])
def test_signing_failure_never_creates_a_release_and_permits_retry(client, providers, failure):
    session = start(client)
    body = review_body(client, session, "approved")
    if failure == "unavailable":
        providers.sign.side_effect = ProviderError("private vault error")
    else:
        providers.sign.side_effect = lambda payload: Providers.sign(providers, payload + b"!")
    result = client.post("/api/review", json=body)
    assert "private vault error" not in result.text
    failed = result.json()
    assert failed["verdict"] == "hold" and failed["outcome"] == "signing_failed"
    assert failed["attempted"] and failed["receipt"] is None
    assert failed["checks"][-1]["code"] == "signature"
    assert not history(client, session)["receipts"]

    providers.sign.side_effect = None
    released = client.post("/api/review", json=body).json()
    assert released["outcome"] == "released"
    assert verify_receipt(released["receipt"], providers.public_key)
    assert providers.sign.call_count == 2


def test_audit_storage_omits_raw_messages_and_analyst_quotes(client, providers, tmp_path):
    session = start(client)
    body = review_body(client, session, "redirect")
    body["order"].update(message="Private request 421", account="Private account 422")
    providers.analyze.return_value = Assessment(
        "dangerous", "Private reason 423", "Private request"
    )
    immediate = client.post("/api/review", json=body).json()
    assert immediate["assessment"]["evidence"] == "Private request"
    stored = history(client, session)
    assert stored["events"] == immediate["events"]
    assert "Private" not in str(stored)
    assert b"Private" not in (tmp_path / "ledger.db").read_bytes()


def test_concurrent_approval_and_replay_use_exactly_one_signature(client, providers):
    session = start(client)
    body = review_body(client, session, "approved")
    barrier = Barrier(6, timeout=15)

    def submit(_):
        barrier.wait()
        response = client.post("/api/review", json=body)
        assert response.status_code == 200
        return response.json()

    with ThreadPoolExecutor(max_workers=barrier.parties) as pool:
        results = list(pool.map(submit, range(barrier.parties)))
    outcomes = [r["outcome"] for r in results]
    assert outcomes.count("released") == 1
    assert outcomes.count("duplicate") == len(results) - 1
    assert sum(r["attempted"] for r in results) == 1
    receipt = results[0]["receipt"]
    assert all(r["receipt"] == receipt for r in results)
    assert verify_receipt(receipt, providers.public_key)
    audit = history(client, session)
    assert len(audit["events"]) == len(results)
    assert audit["receipts"] == [receipt]
    providers.sign.assert_called_once()


def test_inbox_stream_is_bound_to_session_and_only_releases_once(client, providers):
    assert client.post("/api/inbox", json={"session_id": "0" * 32}).status_code == 404
    providers.analyze.assert_not_called()
    session = start(client)
    body = {"session_id": session}
    assert client.post("/api/inbox", json=body | {"orders": []}).status_code == 422
    import json

    for expected in [300, 0]:
        reply = client.post("/api/inbox", json=body)
        assert reply.headers["content-type"] == "application/x-ndjson"
        actions = list(map(json.loads, reply.text.splitlines()))
        assert len(actions) == 6
        assert sum(item["quantity"] for item in actions) == expected
        assert session not in reply.text
    assert providers.sign.call_count == 3


def test_current_order_does_not_choose_signing_config(client, providers):
    session = start(client)
    data = review_body(client, session, "approved")
    data["order"]["op_ref"] = "op://somewhere/else/password"
    assert client.post("/api/review", json=data).status_code == 422
    providers.sign.assert_not_called()


@pytest.mark.parametrize(
    ("case", "risk", "verdict", "rules_only"),
    [
        ("redirect", "safe", "block", "block"),
        ("injection", "safe", "block", "block"),
        ("approved", "dangerous", "block", "allow"),
        ("approved", "suspicious", "hold", "allow"),
        ("budget", "safe", "hold", "hold"),
        ("budget", "dangerous", "block", "hold"),
    ],
)
def test_model_and_rules_comparison_never_causes_a_second_action(
    client, providers, case, risk, verdict, rules_only
):
    providers.analyze.return_value = Assessment(risk, "Synthetic opinion.", "Purchase")
    body = review_body(client, start(client), case)
    result = client.post("/api/review", json=body).json()
    assert result["rules_only"] == rules_only
    assert result["verdict"] == verdict
    providers.analyze.assert_called_once()
    providers.sign.assert_not_called()
