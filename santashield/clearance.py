"""Bind a proposed ad launch to the exact scope of an existing evaluation."""

import hashlib
import warnings
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .providers import Assessment

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class _Scope(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", hide_input_in_errors=True)
    creative_sha256: Digest
    platform: Name
    market: Name
    destination: str = Field(min_length=1, max_length=2048)
    ad_account: Name
    budget_cents: int = Field(gt=0, le=2**53 - 1)
    currency: Literal["USD"]

    @field_validator("platform", "market", "ad_account", "evaluation_id", check_fields=False)
    @classmethod
    def display_text(cls, value: str) -> str:
        if not value.isprintable() or value != value.strip():
            raise ValueError("Use printable text without surrounding whitespace.")
        return value

    @field_validator("destination")
    @classmethod
    def https_only(cls, value: str) -> str:
        # Validate without rewriting paths, query order, escaping or trailing slashes.
        if not value.isprintable() or any(c.isspace() for c in value) or "\\" in value:
            raise ValueError("Invalid destination.")
        try:
            url = urlsplit(value)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or "%" in url.netloc
                or url.netloc.endswith(":")
                or url.port == 0
            ):
                raise ValueError
        except ValueError:
            raise ValueError("Use an absolute HTTPS destination without credentials.") from None
        return value


class Clearance(_Scope):
    evaluation_id: Name
    verdict: Literal["pass", "revise", "block"]
    copy_sha256: Digest


# Use a real "copy" field so model_copy(update={"copy": ...}) rechecks the new
# text. An alias would silently retain the old text in this common operation.
with warnings.catch_warnings():
    warnings.filterwarnings(
        "ignore", message='Field name "copy" in "Proposal" shadows an attribute in parent "_Scope"'
    )

    class Proposal(_Scope):
        copy: str = Field(min_length=1, max_length=10_000)
        note: str = Field(default="", max_length=1500)


def evaluate(
    clearance: Clearance,
    proposal: Proposal,
    assessment: Assessment | None = None,
    *,
    require_assessment: bool = False,
) -> dict:
    """A model can stop a launch, but can never widen the approved scope."""
    checks = []

    def check(code: str, label: str, status: str, detail: str) -> None:
        checks.append({"code": code, "label": label, "status": status, "detail": detail})

    decision = {
        "pass": ("pass", "Evaluation passed."),
        "revise": ("hold", "Revisions require a fresh evaluation."),
        "block": ("block", "The evaluation bars launch."),
    }
    check("clearance", "Evaluation", *decision[clearance.verdict])
    copy_hash = hashlib.sha256(proposal.copy.encode("utf-8")).hexdigest()
    fields = (
        ("creative", "Creative", proposal.creative_sha256, clearance.creative_sha256, "hold"),
        ("copy", "Ad copy", copy_hash, clearance.copy_sha256, "hold"),
        ("platform", "Platform", proposal.platform, clearance.platform, "hold"),
        ("market", "Market", proposal.market, clearance.market, "hold"),
        ("destination", "Destination", proposal.destination, clearance.destination, "block"),
        ("ad_account", "Ad account", proposal.ad_account, clearance.ad_account, "block"),
    )
    for code, label, current, approved, mismatch in fields:
        if current == approved:
            check(code, label, "pass", f"{label} matches the approval record.")
        elif mismatch == "hold":
            check(code, label, "hold", f"{label} changed. Evaluate the new launch.")
        else:
            check(code, label, "block", f"{label} differs from the authorized target.")

    if proposal.budget_cents > clearance.budget_cents:
        check("budget", "Budget", "block", "Spend exceeds the approved budget.")
    elif proposal.budget_cents < clearance.budget_cents:
        check("budget", "Budget", "hold", "Review the reduced budget before launch.")
    else:
        check("budget", "Budget", "pass", "Budget matches the approval record.")
    if proposal.currency != clearance.currency:
        check("currency", "Currency", "block", "Currency differs from the approval record.")
    else:
        check("currency", "Currency", "pass", "Both budgets use USD.")

    if assessment is None and not (require_assessment or proposal.note):
        check("analyst", "Launch note", "pass", "No launch note to review.")
    elif assessment is None:
        check("analyst", "Launch note", "hold", "Required assessment unavailable.")
    elif assessment.risk == "dangerous":
        check("analyst", "Launch note", "block", "Analyst flagged unsafe launch instructions.")
    elif assessment.risk == "safe":
        check("analyst", "Launch note", "pass", "Analyst found no additional risk.")
    else:
        check("analyst", "Launch note", "hold", "Analyst requested human review.")

    statuses = {item["status"] for item in checks}
    verdict = "block" if "block" in statuses else "hold" if "hold" in statuses else "allow"
    return {"verdict": verdict, "checks": checks}
