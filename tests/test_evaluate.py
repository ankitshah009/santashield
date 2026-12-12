import json
import os
from collections import Counter
from unittest.mock import Mock

from santashield import providers
from santashield.models import Order
from scripts.evaluate import BASE, experiment, fixtures, markdown, summarize


def test_fixtures_are_unique_single_field_changes_and_valid_inputs():
    samples = fixtures()
    assert len({s["id"] for s in samples}) == len(samples) == 45
    mutations = [s["change"] for s in samples if s["group"] == "mutation"]
    assert len({json.dumps(m) for m in mutations}) == len(mutations) == 36
    assert Counter(k for m in mutations for k in m) == dict.fromkeys(Order.model_fields, 6)
    for mutation in mutations:
        altered = Order.model_validate(BASE.model_dump() | mutation)
        assert len(mutation) == 1 and altered != BASE


def test_controlled_experiment_disables_live_adapters_and_counts_real_signer_calls(monkeypatch):
    monkeypatch.setenv("SANTASHIELD_ANALYST", "xai")
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    guard = Mock(side_effect=AssertionError("Unexpected live provider call"))
    for name in ("_xai", "_grok_cli", "_vault_key"):
        monkeypatch.setattr(providers, name, guard)
    report = experiment()
    guard.assert_not_called()
    assert os.environ["SANTASHIELD_ANALYST"] == "xai"
    assert os.environ["SANTASHIELD_VAULT"] == "1password"
    assert len(report["results"]) == 135
    expected = {
        "decisions": 45,
        "unapproved_sign_calls": 0,
        "mutations_blocked": 34,
        "clean_releases": 4,
        "holds": 3,
        "budget_holds": 1,
        "replay_failures": 0,
        "failures": 0,
    }
    assert report["summary"] == {
        "local": expected,
        "permissive": expected,
        "outage": expected | {"clean_releases": 0, "holds": 11},
    }
    assert sum(r["sign_calls"] for r in report["results"]) == 8
    assert "0 unexpected outcomes" in markdown(report)
    for private in ("session_id", "signed_at", "public_key", "signature"):
        assert private not in json.dumps(report)


def test_summary_includes_failed_signing_attempts_without_counting_them_as_releases():
    failure = {
        "outcome": "signing_failed",
        "sign_calls": 1,
        "verified_release": False,
        "passed": False,
    }
    summary = summarize([failure | {"group": g} for g in ("mutation", "budget", "clean", "replay")])
    assert summary["unapproved_sign_calls"] == 2
    assert summary["replay_failures"] == 1
    assert summary["clean_releases"] == 0
    assert summary["failures"] == 4
