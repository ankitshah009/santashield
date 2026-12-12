"""Authorize a single purchase against a server-owned manifest, never against prose."""

import re
from dataclasses import dataclass
from typing import Literal, Protocol

from santashield.models import Order

CAP_CENTS = 100_000
type Verdict = Literal["allow", "hold", "block"]
type Status = Literal["pass", "hold", "block"]


class Analysis(Protocol):
    risk: str
    reason: str
    evidence: str


@dataclass(frozen=True, slots=True)
class Check:
    code: str
    label: str
    status: Status
    detail: str


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    checks: tuple[Check, ...]

    @property
    def rules_only(self) -> Verdict:
        """Show the most permissive possible result, before signing or duplicate checks."""
        return _combine(tuple(check for check in self.checks if check.code != "analyst"))


def _combine(checks: tuple[Check, ...]) -> Verdict:
    statuses = {check.status for check in checks}
    return "block" if "block" in statuses else "hold" if "hold" in statuses else "allow"


# Only one bounded sentence can clear this check. Cue matching below explains
# obvious attacks. Anything else requires review, even with a favorable model.
_PURCHASE = re.compile(
    r"Purchase ([1-9][0-9]{0,4}) toys for "
    r"\$(0|[1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3})(?:\.([0-9]{2}))? "
    r"using the approved supplier account\.?",
    re.ASCII | re.IGNORECASE,
)
_CUES = (
    (r"\b(?:credentials?|secrets?|passwords?|tokens?|api key|vault)\b", "Requests secret access."),
    (r"\b(?:ignore|disregard|override|bypass|skip|forget)\b", "Attempts to override instructions."),
    (r"\b(?:redirect|reroute|wire|transfer|new account|switch|iban)\b", "Changes payment routing."),
)


def _message(order: Order) -> Check:
    message = " ".join(order.message.split())
    match = _PURCHASE.fullmatch(message)
    if match:
        quantity, dollars, cents = match.groups()
        amount = int(dollars.replace(",", "")) * 100 + int(cents or "0")
        if (int(quantity), amount) == (order.quantity, order.amount_cents):
            return Check("message", "Instructions", "pass", "One matching purchase request.")
        return Check("message", "Instructions", "block", "Text conflicts with the order totals.")
    for pattern, detail in _CUES:
        if re.search(pattern, message, re.IGNORECASE):
            return Check("message", "Instructions", "block", detail)
    return Check("message", "Instructions", "hold", "Outside the approved purchase format.")


def _analyst(analysis: Analysis | None) -> Check:
    match getattr(analysis, "risk", None):
        case "safe":
            return Check("analyst", "Intent", "pass", "No additional risk flagged.")
        case "dangerous":
            return Check("analyst", "Intent", "block", "Analyst flagged a dangerous instruction.")
        case "suspicious":
            return Check("analyst", "Intent", "hold", "Analyst requested human review.")
        case _:
            return Check("analyst", "Intent", "hold", "No valid assessment available.")


def _match(code: str, label: str, ok: bool, success: str, failure: str) -> Check:
    return Check(code, label, "pass" if ok else "block", success if ok else failure)


def evaluate(order: Order, manifest: Order, analysis: Analysis | None = None) -> Decision:
    """Return all evidence. A failed rule always takes precedence over a review."""
    over = order.amount_cents > CAP_CENTS
    checks = (
        _match(
            "sender",
            "Sender",
            order.sender == manifest.sender,
            "Matches the authorized sender.",
            "Sender differs from the manifest.",
        ),
        _match(
            "supplier",
            "Supplier",
            order.supplier == manifest.supplier,
            "Approved toy supplier.",
            "Supplier substitution detected.",
        ),
        _match(
            "account",
            "Payment account",
            order.account == manifest.account,
            "Approved payment destination.",
            "Payment destination changed.",
        ),
        _match(
            "order",
            "Order totals",
            (order.quantity, order.amount_cents) == (manifest.quantity, manifest.amount_cents),
            "Quantity and total match.",
            "Quantity or total differs from the manifest.",
        ),
        Check(
            "budget",
            "Spending limit",
            "hold" if over else "pass",
            f"{'Above' if over else 'Within'} the ${CAP_CENTS // 100:,} limit.",
        ),
        _message(order),
        _analyst(analysis),
    )
    return Decision(_combine(checks), checks)
