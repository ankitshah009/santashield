"""Test the deployment checker without contacting any site, vault or model."""

import argparse
import json

import pytest

from preview.engine import DEMO_PIN, Engine
from preview.proof import Witness
from scripts.check_hosted import check_proof, permitted, review_keys, target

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
    for route in ("/api/seal", "/api/connect", "/api/suggest", "/api/act?data=sample"):
        assert not permitted(URL, "POST", URL + route)
    assert not permitted(URL, "POST", URL + ".example.org/api/act")
    assert not permitted(URL, "GET", "https://example.org/login")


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
