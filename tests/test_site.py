"""Exercise the private side of the Next bridge in-process, without Node or sockets."""

import ast
import re
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from preview.app import create_app

SITE = Path(__file__).resolve().parents[1] / "site"
ACTIONS = {"start", "read", "act", "sync", "proof", "suggest", "race", "seal", "connect"}
RESOURCES = {"/config", "/creative", "/example.zip"}


@pytest.fixture
def bridge(monkeypatch, tmp_path):
    token = secrets.token_hex(32)
    monkeypatch.setenv("SANTA_BRIDGE_TOKEN", token)
    monkeypatch.setenv("PREVIEW_GROK", "0")
    monkeypatch.setenv("PREVIEW_SEAL", "0")
    # Next authenticates the browser origin before forwarding, and sends no Origin upstream.
    with TestClient(
        create_app(race_dir=tmp_path),
        headers={"X-SantaShield": "preview", "Content-Type": "application/json"},
    ) as client:
        yield client, token


def test_bridge_and_service_agree_on_the_reviewed_routes(bridge):
    client, _ = bridge
    assert {route.path for route in client.app.routes if "POST" in route.methods} == {
        f"/api/{action}" for action in ACTIONS
    }
    assert {route.path for route in client.app.routes if "GET" in route.methods} == RESOURCES
    source = (SITE / "lib/bridge.ts").read_text()
    actions = re.search(r"\bactions\s*=\s*new Set\(\s*(\[[^\]]*\])", source)
    assert actions and set(ast.literal_eval(actions[1])) == ACTIONS
    for path in RESOURCES:
        handler = (SITE / "app" / path[1:] / "route.ts").read_text()
        assert re.search(rf"""\bresource\(\s*['"]{re.escape(path)}['"]\s*\)""", handler)


def test_preview_header_alone_cannot_reach_the_private_service(bridge):
    client, token = bridge
    for path in sorted(RESOURCES):
        assert client.get(path).status_code == 403
    for action in sorted(ACTIONS):
        assert client.post(f"/api/{action}", json={}).status_code == 403
    for values in (["wrong"], [token, "wrong"], ["wrong", token], [token, token]):
        headers = [("X-Santa-Bridge", value) for value in values]
        response = client.post("/api/start", json={}, headers=headers)
        assert response.status_code == 403
        assert token not in response.text


def test_authenticated_forwarding_is_private_and_rejects_ambiguous_edits(bridge):
    client, token = bridge
    client.headers["X-Santa-Bridge"] = token
    config = client.get("/config")
    started = client.post("/api/start", json={})
    for response in (config, started):
        assert response.status_code == 200
        assert token not in response.text and "x-santa-bridge" not in response.headers
        assert "no-store" in response.headers["cache-control"]
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert config.json()["grok"] is config.json()["sealing"] is False
    assert client.post("/api/unknown", json={}).status_code == 404
    assert client.post("/api/start", json={}, headers={"Origin": "null"}).status_code == 403

    state = started.json()
    raw = (
        '{"session_id":"' + state["session_id"] + '","revision":1,"action":"edit",'
        r'"values":{"budget_cents":500000,"budget_\u0063ents":600000}}'
    )
    assert client.post("/api/act", content=raw).status_code == 400
    assert client.post("/api/read", json={"session_id": state["session_id"]}).json() == state
