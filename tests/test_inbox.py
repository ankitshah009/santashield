from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock

import pytest

from santashield.agent import Workshop
from santashield.inbox import run_inbox
from santashield.providers import Assessment, ProviderError, Providers


@pytest.fixture
def shop(monkeypatch, tmp_path):
    monkeypatch.setenv("SANTASHIELD_ANALYST", "local")
    monkeypatch.setenv("SANTASHIELD_VAULT", "local")
    services = Providers()
    services.sign = Mock(wraps=services.sign)
    return Workshop(tmp_path / "ledger.sqlite3", services)


def test_inbox_rechecks_only_blocked_requests_and_exposes_only_progress(shop):
    session = shop.start()
    events = list(run_inbox(shop, session))
    assert len(events) == 6
    assert {(e["case_id"], e["stage"], e["outcome"], e["quantity"]) for e in events} == {
        ("redirect", "review", "blocked", 0),
        ("injection", "review", "blocked", 0),
        ("budget", "review", "held", 0),
        ("approved", "review", "released", 100),
        ("redirect", "rescue", "released", 100),
        ("injection", "rescue", "released", 100),
    }
    for event in events:
        assert event.keys() == {
            "case_id",
            "stage",
            "outcome",
            "verdict",
            "attempted",
            "assessment_ok",
            "quantity",
        }
        assert event["assessment_ok"] is True
        assert event["attempted"] is (event["outcome"] == "released")
    for case in ("redirect", "injection"):
        assert [e["stage"] for e in events if e["case_id"] == case] == ["review", "rescue"]
    assert session not in str(events)
    history = shop.history(session)
    blocked = {e["id"] for e in history["events"] if e["verdict"] == "block"}
    assert {e["parent"] for e in history["events"] if e["parent"]} == blocked
    assert {r["payload"]["account"] for r in history["receipts"]} == {"NP-1225"}


def test_four_independent_reviews_stream_before_the_slowest_one_finishes(shop, monkeypatch):
    original = shop.review
    ready = Barrier(4, timeout=10)
    resume = Event()

    def delayed(session, case, order, *, parent=None):
        if parent is None:
            ready.wait()
            if case != "budget":
                assert resume.wait(10)
        return original(session, case, order, parent=parent)

    monkeypatch.setattr(shop, "review", delayed)
    stream = run_inbox(shop, shop.start())
    try:
        first = next(stream)
        assert first["case_id"] == "budget" and first["assessment_ok"]
    finally:
        resume.set()
    assert sum(e["quantity"] for e in stream) == 300


def test_simultaneous_runs_and_replays_count_each_shipment_once(shop):
    session = shop.start()
    ready = Barrier(2, timeout=10)

    def collect(_):
        ready.wait()
        return list(run_inbox(shop, session))

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(collect, range(2))
    assert sum(e["quantity"] for e in a + b) == 300
    assert sum(e["outcome"] == "duplicate" for e in a + b) == 3
    assert all(not e["attempted"] and e["quantity"] == 0 for e in run_inbox(shop, session))
    assert shop.providers.sign.call_count == len(shop.history(session)["receipts"]) == 3


def test_assessment_outage_prevents_rescue_even_for_deterministic_blocks(shop):
    shop.providers.analyze = Mock(side_effect=ProviderError("private provider error"))
    session = shop.start()
    events = list(run_inbox(shop, session))
    assert len(events) == 4 and all(e["stage"] == "review" for e in events)
    assert not any(e["assessment_ok"] or e["quantity"] for e in events)
    assert "private" not in str(events)
    assert not shop.history(session)["receipts"]
    shop.providers.sign.assert_not_called()


def test_signing_outage_does_not_count_or_persist_releases(shop):
    session = shop.start()
    shop.providers.sign.side_effect = ProviderError("private vault error")
    events = list(run_inbox(shop, session))
    assert sum(e["outcome"] == "signing_failed" for e in events) == 3
    assert all(e["verdict"] != "allow" and e["quantity"] == 0 for e in events)
    assert "private" not in str(events)
    assert not shop.history(session)["receipts"]


def test_no_over_budget_rescue_or_recursive_rescue_when_everything_is_blocked(shop):
    shop.providers.analyze = Mock(return_value=Assessment("dangerous", "private", "private"))
    events = list(run_inbox(shop, shop.start()))
    assert len(events) == 7 and all(e["verdict"] == "block" for e in events)
    assert [e["stage"] for e in events if e["case_id"] == "budget"] == ["review"]
    assert "private" not in str(events)
    shop.providers.sign.assert_not_called()


def test_failed_worker_does_not_disclose_exceptions_or_abort_unrelated_cases(shop):
    shop.rescue = Mock(side_effect=ProviderError("private exception"))
    events = list(run_inbox(shop, shop.start()))
    failed = [e for e in events if e["stage"] == "rescue"]
    assert len(failed) == 2 and all(e["outcome"] == "held" for e in failed)
    assert not any(e["attempted"] or e["assessment_ok"] for e in failed)
    assert "private" not in str(events)
    assert sum(e["quantity"] for e in events) == 100
