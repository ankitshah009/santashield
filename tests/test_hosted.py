"""Test the deployment checker without contacting any site, vault or model."""

import argparse
import json

import pytest

from preview.engine import DEMO_PIN, Engine
from preview.proof import Witness
from scripts.check_hosted import (
    CheckFailure,
    check_mcp,
    check_proof,
    permitted,
    review_keys,
    target,
)

URL = "https://santashield.vercel.app"


@pytest.mark.parametrize(
    "url", [URL, "https://santashield-0ab-cd.vercel.app", "http://127.0.0.1:8135"]
)
def test_project_origin(url):
    assert target(url + "/") == url


@pytest.mark.parametrize(
    "bad",
    [
        "https://example.org",
        URL + ".example.org",
        URL + "/login",
        URL + "?preview=true",
        URL + "#unexpected",
        "https://a:b@santashield.vercel.app",
        "http://santashield.vercel.app",
        "http://127.0.0.1:65536",
    ],
)
def test_no_redirect_or_secret_bearing_target(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        target(bad)


def test_network_is_limited_to_sample_resources():
    assert permitted(URL, "GET", URL + "/login")
    assert permitted(URL, "GET", URL + "/example.zip")
    assert permitted(URL, "GET", URL + "/_next/static/chunks/sample.js?dpl=sample")
    assert permitted(URL, "POST", URL + "/api/act")
    assert permitted(URL, "POST", URL + "/mcp")
    assert not permitted(URL, "GET", URL + "/mcp")
    assert not permitted(URL, "POST", URL + "/mcp?token=hidden")
    assert not permitted(URL, "POST", "https://example.org/mcp")
    for route in ("/api/seal", "/api/connect", "/api/suggest", "/api/act?data=sample"):
        assert not permitted(URL, "POST", URL + route)
    assert not permitted(URL, "POST", URL + ".example.org/api/act")
    assert not permitted(URL, "GET", "https://example.org/login")


@pytest.mark.parametrize("path", ["/", "/login", "/review", "/scenario", "/verify", "/grok"])
def test_page_and_next_navigation(path):
    assert permitted(URL, "GET", URL + path)
    assert permitted(URL, "GET", URL + path + "?_rsc")
    assert permitted(URL, "GET", URL + path + "?_rsc=3qY29-A_z")
    assert not permitted(URL, "POST", URL + path)
    assert not permitted(URL, "POST", URL + path + "?_rsc=current")


@pytest.mark.parametrize(
    "path",
    [
        "/login?_rsc=",
        "/scenario?_rsc=one&_rsc=two",
        "/verify?_rsc=one&token=hidden",
        "/review?redirect=/login",
        "/review?_rsc=../login",
        "/review#judge=bad",
        "/example.zip?_rsc=abc",
        "/config?_rsc=abc",
        "/workspace/api?_rsc=abc",
        "/api/start?_rsc=abc",
        "/operator?_rsc=abc",
        "/mcp?_rsc=abc",
        "/grok?text=hello",
    ],
)
def test_navigation_cache_key_does_not_widen_api_or_query_access(path):
    assert not permitted(URL, "GET", URL + path)


def mcp_exchange(case="payee"):
    def rpc(method, number, result, params=None):
        base = {"jsonrpc": "2.0", "id": number}
        return base | {"method": method, "params": params or {}}, 200, base | {"result": result}

    tool = {"name": "check_gift_order"}
    output = {
        "scenario": case,
        "decision": "BLOCKED" if case == "payee" else "MATCH",
        "synthetic": True,
        "executed": False,
    }
    return [
        rpc("initialize", 1, {"capabilities": {"tools": {}}}),
        ({"jsonrpc": "2.0", "method": "notifications/initialized"}, 202, None),
        rpc("tools/list", 2, {"tools": [tool]}),
        rpc(
            "tools/call", 3, {"structuredContent": output}, tool | {"arguments": {"scenario": case}}
        ),
    ]


@pytest.mark.parametrize("case", ["payee", "original"])
def test_mcp_correlates_responses_even_when_observed_out_of_order(case):
    check_mcp(mcp_exchange(case)[::-1], case)


def test_mcp_requires_four_distinct_exchanges():
    calls = mcp_exchange()
    for invalid in (calls[:-1], calls + calls[:1], calls[:2] + calls[:2]):
        with pytest.raises(CheckFailure):
            check_mcp(invalid, "payee")


@pytest.mark.parametrize("issue", ["id", "notification", "error", "executed", "scenario"])
def test_mcp_rejects_wrong_ids_errors_or_unexpected_execution(issue):
    calls = mcp_exchange()
    if issue == "id":
        calls[2][2]["id"] = 1
    elif issue == "notification":
        calls[1][0]["id"] = None
    elif issue == "error":
        calls[3][2]["error"] = {"code": -32600}
    elif issue == "executed":
        calls[3][2]["result"]["structuredContent"]["executed"] = True
    else:
        calls[3][0]["params"]["arguments"]["scenario"] = "original"
    with pytest.raises(CheckFailure):
        check_mcp(calls, "payee")


def test_requires_hosted_review_and_distinct_keys():
    given = {
        "hosted": True,
        "grok": False,
        "sealing": False,
        "vault_status": "disabled",
        "approval_key": DEMO_PIN,
        "witness_key": "a" * 64,
        "audit_key": "b" * 64,
    }
    witness, audit = review_keys(given)
    assert witness["public_key"] == given["witness_key"]
    assert audit["public_key"] == given["audit_key"]
    for change in (
        {"hosted": False},
        {"grok": True},
        {"sealing": True},
        {"vault_status": "configured"},
        {"approval_key": "c" * 64},
        {"audit_key": given["witness_key"]},
        {"witness_key": "short"},
    ):
        with pytest.raises(RuntimeError):
            review_keys(given | change)


def test_download_must_match_the_observed_review():
    witness = Witness()
    keys = {"public_key": witness.public_key, "approval_key": DEMO_PIN}
    engine = Engine()
    try:
        session = engine.start()["session_id"]
        ready = engine.act(session, 1, "restore")
        engine.act(session, 2, "activate")
        edited = engine.act(session, 3, "edit", {"budget_cents": 729_913})
        raw = json.dumps(witness.issue(edited)).encode()
        check_proof(raw, keys)
        # A valid earlier proof is not valid evidence for the exercise.
        with pytest.raises(RuntimeError):
            check_proof(json.dumps(witness.issue(ready)).encode(), keys)
        with pytest.raises(RuntimeError):
            check_proof(raw.replace(b"729913", b"729914"), keys)
        with pytest.raises(ValueError):
            check_proof(raw.replace(b'{"payload":', b'{"payload": null, "payload":'), keys)
    finally:
        engine.close()
