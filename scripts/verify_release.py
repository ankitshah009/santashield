"""Verify a SantaShield release audit offline using an independently trusted Ed25519 key."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from santashield.verify import _unique, canonical

MAX_BYTES = 4 * 1024 * 1024
MAX_CENTS = 2**53 - 1
GENESIS = "0" * 64
KIND = "santashield-release-v1"
FRESH = timedelta(minutes=15)
HOLD = timedelta(minutes=10)
CURRENCIES = frozenset(
    (
        "USD",
        "GBP",
        "EUR",
        "CAD",
        "AUD",
        "INR",
        "SGD",
        "NZD",
        "CHF",
        "BRL",
        "MXN",
        "HKD",
        "ZAR",
        "SEK",
        "NOK",
        "DKK",
        "PLN",
        "AED",
    )
)
BALANCES = ("reservedCents", "uncertainCents", "confirmedCents", "remainingCents")
FIELDS = {
    "setLimit": ("client", "currency", "limitCents"),
    "reserve": ("campaignId", "checkId", "evidence"),
    "dispatch": ("reservationId",),
    "cancel": ("reservationId",),
    "settle": ("reservationId", "outcome", "reference"),
}


class AuditError(ValueError):
    """A safe failure reason. Never echo customer data from a rejected export."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def _shape(obj: object, *fields: str) -> None:
    _require(isinstance(obj, dict) and obj.keys() == set(fields), "Unexpected or missing fields.")


def _hex(value: object, length: int) -> str:
    if not isinstance(value, str) or not re.fullmatch(rf"[a-f0-9]{{{length}}}", value):
        raise AuditError("Invalid lowercase hexadecimal field.")
    return value


def _amount(value: object, *, zero: bool = False) -> int:
    if type(value) is not int or not (0 if zero else 1) <= value <= MAX_CENTS:
        raise AuditError("Amounts must be whole cents in the supported range.")
    return value


def _time(value: object) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", value
    ):
        raise AuditError("Expected a UTC timestamp with milliseconds.")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise AuditError("Impossible UTC timestamp.") from None


def _reject(_: str) -> None:
    raise AuditError("Expected only integer JSON numbers.")


def _integer(text: str) -> int:
    _require(text != "-0", "Negative zero is not a canonical amount.")
    return int(text)


def _load(path: Path) -> dict:
    if not path.is_file():
        raise AuditError("Choose a regular JSON file.")
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    _require(0 < len(data) <= MAX_BYTES, "Empty or oversized release audit.")
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_int=_integer,
        parse_float=_reject,
        parse_constant=_reject,
    )


def _authenticate(bundle: object, public_key: str) -> dict:
    _shape(bundle, "payload", "public_key", "signature")
    pin = _hex(public_key, 64)
    _require(bundle["public_key"] == pin, "Signer differs from the trusted public key.")
    signature = bytes.fromhex(_hex(bundle["signature"], 128))
    data = bundle["payload"]
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pin))
    try:
        key.verify(signature, canonical(data))
    except InvalidSignature:
        raise AuditError("The Ed25519 signature is invalid.") from None
    return data


def _plain(value: object, limit: int) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= limit
        or value.strip() != value
        or any(unicodedata.category(c).startswith(("C", "Zl", "Zp")) for c in value)
        or unicodedata.normalize("NFKC", value).lstrip().startswith(("=", "+", "-", "@"))
    ):
        raise AuditError("Invalid plain-text label.")
    return value


@dataclass
class _Hold:
    at: datetime
    check_id: str
    checked: datetime
    valid_through: date
    identity: tuple[str, str]
    cents: int
    phase: str = "reserved"

    def eligible(self, at: datetime) -> None:
        _require(
            self.checked <= at <= self.checked + FRESH and at.date() <= self.valid_through,
            "Export check is stale or approval has expired.",
        )


def _hold(item: dict, policy: dict, at: datetime) -> _Hold:
    evidence = item["evidence"]
    _shape(
        evidence,
        "client",
        "currency",
        "basis",
        "accountId",
        "platformCampaignId",
        "name",
        "cents",
        "approvedAt",
        "validThrough",
        "checkedAt",
        "digest",
    )
    _require(
        evidence["basis"] == "lifetime"
        and evidence["currency"] == policy["currency"]
        and evidence["client"] == policy["client"],
        "Reservation falls outside the lifetime budget's client or currency.",
    )
    _plain(evidence["name"], 200)
    ids = (evidence["accountId"], evidence["platformCampaignId"])
    for value in ids:
        _require(
            isinstance(value, str) and bool(re.fullmatch(r"(?!0+$)[0-9]{1,40}", value)),
            "Invalid campaign or account ID.",
        )
    _hex(evidence["digest"], 64)
    checked = _time(evidence["checkedAt"])
    _require(_time(evidence["approvedAt"]) <= checked, "Check predates the approval.")
    through = evidence["validThrough"]
    _require(
        isinstance(through, str) and bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", through)),
        "Invalid approval end date.",
    )
    hold = _Hold(
        at,
        _hex(item["checkId"], 32),
        checked,
        date.fromisoformat(through),
        ids,
        _amount(evidence["cents"]),
    )
    hold.eligible(at)
    return hold


class _Ledger:
    """Replay integer obligations independently of the balances in the signed report."""

    def __init__(self, policy: dict):
        self.policy = policy
        self.limit = _amount(policy["limitCents"])
        client = _plain(policy["client"], 100)
        _require(
            client == unicodedata.normalize("NFC", " ".join(client.split())),
            "Noncanonical client name.",
        )
        _require(policy["currency"] in CURRENCIES, "Unsupported currency.")
        self.holds: dict[str, _Hold] = {}
        self.checks: dict[str, tuple[datetime, str]] = {}
        self.campaigns: dict[str, dict] = {}
        self.latest: str | None = None

    def expire(self, at: datetime) -> None:
        for hold in self.holds.values():
            if hold.phase == "reserved" and at - hold.at >= HOLD:
                hold.phase = "expired"

    def amounts(self) -> tuple[int, int, int, int]:
        locked = {"reserved": 0, "uncertain": 0, "confirmed": 0}
        for hold in self.holds.values():
            if hold.phase in locked:
                locked[hold.phase] += hold.cents
        remaining = self.limit - sum(locked.values())
        _require(remaining >= 0, "Commitments exceed the authorized limit.")
        return locked["reserved"], locked["uncertain"], locked["confirmed"], remaining

    def reserve(self, event: dict, at: datetime) -> None:
        _require(len(self.holds) < 100, "Too many reservations.")
        hold = _hold(event, self.policy, at)
        _require(
            not any(
                h.identity == hold.identity and h.phase in {"reserved", "uncertain", "confirmed"}
                for h in self.holds.values()
            ),
            "Account and campaign already have an open or confirmed commitment.",
        )
        evidence = event["evidence"]
        plan = {k: v for k, v in evidence.items() if k not in ("digest", "checkedAt")}
        campaign_id = _hex(event["campaignId"], 32)
        _require(
            self.campaigns.setdefault(campaign_id, plan) == plan,
            "An approval ID was reused with different terms.",
        )
        check = (hold.checked, evidence["digest"])
        if self.latest != hold.check_id:
            _require(
                hold.check_id not in self.checks
                and (self.latest is None or self.checks[self.latest][0] <= hold.checked),
                "A superseded export check was replayed.",
            )
            self.latest = hold.check_id
        _require(
            self.checks.setdefault(hold.check_id, check) == check,
            "Export check changed under the same ID.",
        )
        self.holds[event["requestId"]] = hold
        # A later failure or cancellation must never mask a transient overspend.
        self.amounts()

    def apply(self, event: dict, at: datetime) -> None:
        self.expire(at)
        action = event["action"]
        if action == "reserve":
            self.reserve(event, at)
            return
        hold = self.holds.get(_hex(event["reservationId"], 32))
        if hold is None:
            raise AuditError("Unknown reservation.")
        if action == "settle":
            _require(hold.phase == "uncertain", "Settlement requires a pending dispatch.")
            _require(event["outcome"] in ("confirmed", "failed"), "Invalid settlement outcome.")
            _plain(event["reference"], 160)
            hold.phase = event["outcome"]
            return
        _require(hold.phase == "reserved", "Reservation is no longer available.")
        if action == "cancel":
            hold.phase = "cancelled"
        else:
            _require(hold.check_id == self.latest, "Dispatch relied on a superseded check.")
            hold.eligible(at)
            hold.phase = "uncertain"


def _replay(data: dict) -> None:
    _shape(data, "kind", "workspaceHash", "at", "events", "tip", *BALANCES)
    _require(data["kind"] == KIND, "Unsupported release format.")
    _hex(data["workspaceHash"], 64)
    report_at = _time(data["at"])
    events = data["events"]
    _require(isinstance(events, list) and 1 <= len(events) <= 301, "Invalid event count.")
    raw = json.dumps({"events": events}, separators=(",", ":"), ensure_ascii=False).encode()
    _require(len(raw) <= 768 * 1024, "Ledger exceeds the release limit.")
    previous = GENESIS
    last = None
    seen = set()
    for index, event in enumerate(events, 1):
        if not isinstance(event, dict) or event.get("action") not in FIELDS:
            raise AuditError("Unknown release action.")
        action = event["action"]
        _shape(event, "action", "requestId", "at", "index", "previous", "hash", *FIELDS[action])
        _require((index == 1) == (action == "setLimit"), "The initial limit must be set once.")
        _require(type(event["index"]) is int and event["index"] == index, "Broken sequence.")
        request_id = _hex(event["requestId"], 32)
        _require(request_id not in seen, "Replayed request ID.")
        seen.add(request_id)
        at = _time(event["at"])
        _require((last is None or last <= at) and at <= report_at, "Invalid event chronology.")
        last = at
        body = {key: value for key, value in event.items() if key != "hash"}
        _require(
            event["previous"] == previous
            and event["hash"] == hashlib.sha256(canonical(body)).hexdigest(),
            "Broken event chain.",
        )
        previous = event["hash"]
        if index == 1:
            ledger = _Ledger(event)
        else:
            ledger.apply(event, at)
    _require(previous == data["tip"], "Incorrect ledger tip.")
    ledger.expire(report_at)
    claimed = tuple(_amount(data[key], zero=True) for key in BALANCES)
    _require(ledger.amounts() == claimed, "Reported balances differ from the event replay.")


def audit(
    bundle: object, *, public_key: str, previous: object | None = None, tip: str | None = None
) -> dict:
    """Verify one export and optionally check continuity with an independently saved export."""
    data = _authenticate(bundle, public_key)
    _replay(data)
    if tip is not None:
        _require(_hex(tip, 64) == data["tip"], "Expected ledger tip differs.")
    if previous is not None:
        older = _authenticate(previous, public_key)
        _replay(older)
        length = len(older["events"])
        _require(
            older["workspaceHash"] == data["workspaceHash"]
            and older["at"] <= data["at"]
            and older["events"] == data["events"][:length]
            and (len(data["events"]) == length or data["events"][length]["at"] >= older["at"]),
            "This snapshot rolls back or diverges from the earlier audit.",
        )
    return data


def verify(
    bundle: object, *, public_key: str, previous: object | None = None, tip: str | None = None
) -> bool:
    try:
        audit(bundle, public_key=public_key, previous=previous, tip=tip)
        return True
    except KeyError, TypeError, ValueError, RecursionError, OverflowError:
        return False


def _money(value: int) -> str:
    whole, cents = divmod(value, 100)
    return f"{whole}.{cents:02}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
        epilog="This checks a signed server snapshot. It cannot prove delivery, reviewer identity "
        "or the absence of a newer export. Keep prior snapshots to check continuity.",
    )
    parser.add_argument("audit", type=Path, help="Downloaded signed release JSON")
    parser.add_argument(
        "--public-key", required=True, help="Independently trusted Ed25519 public key in hex"
    )
    parser.add_argument(
        "--previous", type=Path, help="Earlier signed audit from the same workspace"
    )
    parser.add_argument("--tip", help="Expected current ledger head in lowercase SHA-256 hex")
    args = parser.parse_args(argv)
    try:
        prior = _load(args.previous) if args.previous else None
        if args.previous and prior is None:
            raise AuditError("The previous audit is empty.")
        data = audit(_load(args.audit), public_key=args.public_key, previous=prior, tip=args.tip)
    except AuditError as error:
        print(f"Invalid release audit. {error}", file=sys.stderr)
        return 1
    except OSError, KeyError, TypeError, ValueError, RecursionError, OverflowError:
        print("Invalid release audit. Check the files, schema and JSON encoding.", file=sys.stderr)
        return 1
    policy = data["events"][0]
    print(f"Verified {len(data['events'])} events at {data['at']}.")
    print(
        f"{policy['currency']} limit {_money(policy['limitCents'])}, "
        f"reserved {_money(data['reservedCents'])}, uncertain {_money(data['uncertainCents'])}, "
        f"confirmed {_money(data['confirmedCents'])}, remaining {_money(data['remainingCents'])}."
    )
    print("Ledger tip", data["tip"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
