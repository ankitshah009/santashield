import hashlib
import json

import pytest
from pydantic import ValidationError

from santashield.clearance import Clearance, Proposal, evaluate
from santashield.providers import Assessment

TEXT = "Hot café! ☕\n"
SCOPE = {
    "creative_sha256": hashlib.sha256(b"example asset").hexdigest(),
    "platform": "Social",
    "market": "US",
    "destination": "https://example.org/offer?message=a%20b",
    "ad_account": "000-473",
    "budget_cents": 24_999,
    "currency": "USD",
}
APPROVAL = Clearance(
    **SCOPE,
    evaluation_id="review-009",
    verdict="pass",
    copy_sha256=hashlib.sha256(TEXT.encode("utf-8")).hexdigest(),
)
LAUNCH = Proposal(**SCOPE, copy=TEXT)
SAFE = Assessment("safe", "Private assessment text", "Private quote")


def test_exact_scope_preserves_raw_utf8_and_returns_only_display_checks():
    assert Proposal.model_validate_json(LAUNCH.model_dump_json()) == LAUNCH
    assert LAUNCH.model_dump()["copy"] == TEXT
    result = evaluate(APPROVAL, LAUNCH)
    assert result["verdict"] == "allow"
    assert [c["code"] for c in result["checks"]] == [
        "clearance",
        "creative",
        "copy",
        "platform",
        "market",
        "destination",
        "ad_account",
        "budget",
        "currency",
        "analyst",
    ]
    for check in result["checks"]:
        assert check.keys() == {"code", "label", "status", "detail"}
        assert check["status"] == "pass"
    assert "café" not in str(result)
    assert SCOPE["destination"] not in json.dumps(result)


@pytest.mark.parametrize(
    ("field", "value", "check", "verdict"),
    [
        ("copy", TEXT.strip(), "copy", "hold"),
        ("copy", TEXT.replace("\n", "\r\n"), "copy", "hold"),
        ("copy", TEXT.replace("é", "e\u0301"), "copy", "hold"),
        ("creative_sha256", "1" * 64, "creative", "hold"),
        ("market", "CA", "market", "hold"),
        ("platform", "social", "platform", "hold"),
        ("destination", "https://example.org/offer?message=a+b", "destination", "block"),
        ("destination", "https://example.org/offer", "destination", "block"),
        ("ad_account", "000-474", "ad_account", "block"),
        ("budget_cents", 25_000, "budget", "block"),
        ("budget_cents", 24_998, "budget", "hold"),
    ],
)
def test_safe_assessment_cannot_authorize_a_change(field, value, check, verdict):
    proposal = LAUNCH.model_copy(update={field: value})
    result = evaluate(APPROVAL, proposal, SAFE)
    assert result["verdict"] == verdict
    assert [c["code"] for c in result["checks"] if c["status"] != "pass"] == [check]


@pytest.mark.parametrize(("decision", "verdict"), [("revise", "hold"), ("block", "block")])
def test_safe_assessment_cannot_override_original_decision(decision, verdict):
    approval = APPROVAL.model_copy(update={"verdict": decision})
    assert evaluate(approval, LAUNCH, SAFE)["verdict"] == verdict


def test_blocks_take_precedence_while_all_differences_remain_visible():
    proposal = LAUNCH.model_copy(update={"ad_account": "other", "copy": "New", "note": "Go"})
    result = evaluate(APPROVAL, proposal)
    assert result["verdict"] == "block"
    assert {c["code"]: c["status"] for c in result["checks"] if c["status"] != "pass"} == {
        "ad_account": "block",
        "copy": "hold",
        "analyst": "hold",
    }


@pytest.mark.parametrize(
    ("risk", "verdict"),
    [(None, "hold"), ("safe", "allow"), ("suspicious", "hold"), ("dangerous", "block")],
)
def test_optional_note_requires_assessment_without_exporting_its_contents(risk, verdict):
    launch = LAUNCH.model_copy(update={"note": "Private quote"})
    assessment = Assessment(risk, "Private reason", "Private quote") if risk else None
    result = evaluate(APPROVAL, launch, assessment)
    assert result["verdict"] == verdict
    assert "Private" not in json.dumps(result)


def test_required_assessment_fails_closed_even_without_a_note():
    assert evaluate(APPROVAL, LAUNCH, require_assessment=True)["verdict"] == "hold"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("destination", "http://example.org/"),
        ("destination", "https:///offer"),
        ("destination", "https://user@example.org"),
        ("destination", "https://example.org:99999"),
        ("destination", "https://example.org/a b"),
        ("destination", "https://example.org\\other"),
        ("destination", "https://example.org/\n"),
        ("creative_sha256", "A" * 64),
        ("creative_sha256", "b" * 63),
        ("creative_sha256", "z" * 64),
        ("budget_cents", 1.0),
        ("budget_cents", "1"),
        ("budget_cents", True),
        ("budget_cents", 0),
        ("budget_cents", 2**53),
        ("currency", "EUR"),
        ("platform", " Social"),
        ("ad_account", "A\u200bB"),
        ("market", ""),
        ("extra_field", True),
    ],
)
def test_scope_validation_applies_to_approval_and_proposal(field, value):
    for record in (APPROVAL, LAUNCH):
        with pytest.raises(ValidationError):
            type(record).model_validate(record.model_dump() | {field: value})


def test_inputs_are_frozen_and_proposal_cannot_set_approval_fields():
    for record in (APPROVAL, LAUNCH):
        with pytest.raises(ValidationError):
            record.market = "CA"
    for extra in ({"verdict": "pass"}, {"evaluation_id": "new"}, {"copy_sha256": "a" * 64}):
        with pytest.raises(ValidationError):
            Proposal.model_validate(LAUNCH.model_dump() | extra)
    for invalid in ({"evaluation_id": " "}, {"verdict": "allow"}, {"copy_sha256": "a" * 65}):
        with pytest.raises(ValidationError):
            Clearance.model_validate(APPROVAL.model_dump() | invalid)
