"""Attest a publisher snapshot and its ordered history with a second Ed25519 key.

Pin both keys independently. The witness key lasts for one process. This proves
what that witness signed at export, including a possible pause. It cannot prove
that the simulator reported every change, authenticate an external publisher or
detect replay of an entire older proof without a separately saved checkpoint.
The verifier checks the recorded creative digest, not the original image bytes.
"""

import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import NoReturn

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from santashield.ad_signer import verify_manifest
from santashield.verify import _hex, _unique, canonical

_KIND = "publisher-proof-v1"
_SNAPSHOT = (
    "publisher_id",
    "revision",
    "status",
    "matched",
    "signature_valid",
    "manifest",
    "approved",
    "current",
    "changes",
)
_FIELDS = (
    "platform",
    "market",
    "destination",
    "ad_account",
    "budget_cents",
    "currency",
    "evaluation_id",
    "creative_sha256",
    "copy",
)
_EVENT = {"revision", "action", "status", "changed_fields", "detail", "changes", "at"}
_LIMIT = 16 * 1024 * 1024
_ERROR = "Invalid publisher proof. Check the evidence and both trusted keys."
_INVALID = (KeyError, TypeError, ValueError, OverflowError, RecursionError, InvalidSignature)
_SECRET = re.compile(
    rb"\b(?:xai-|ops_|opsv_|sk-)[A-Za-z0-9_.-]{24,}|-----BEGIN [ A-Z]*PRIVATE KEY-----"
)


def _require(valid: bool) -> None:
    if not valid:
        raise ValueError(_ERROR)


def _chain(events: list) -> list[dict]:
    previous = "0" * 64
    links = []
    for index, event in enumerate(events, 1):
        link = {"index": index, "previous": previous, "event": event}
        previous = hashlib.sha256(canonical(link)).hexdigest()
        links.append(link | {"hash": previous})
    return links


def _validate_ad(ad: dict) -> None:
    _require(isinstance(ad, dict) and ad.keys() == {*_FIELDS, "copy_sha256"})
    _require(type(ad["budget_cents"]) is int and 0 < ad["budget_cents"] < 2**53)
    _require(all(isinstance(ad[k], str) and ad[k] for k in _FIELDS if k != "budget_cents"))
    _require(_hex(ad["creative_sha256"], 32).hex() == ad["creative_sha256"])
    _require(hashlib.sha256(ad["copy"].encode("utf-8")).hexdigest() == ad["copy_sha256"])


def _validate_history(payload: dict, events: list) -> None:
    approved = payload["approved"]
    previous = None
    for revision, event in enumerate(events, 1):
        _require(isinstance(event, dict) and event.keys() == _EVENT)
        _require(type(event["revision"]) is int and event["revision"] == revision)
        _require(datetime.fromisoformat(event["at"]).utcoffset() == timedelta(0))
        _require(isinstance(event["detail"], str) and bool(event["detail"].strip()))
        action, changes, status = event["action"], event["changes"], event["status"]
        _require(action in {"start", "edit", "restore", "activate", "drift"})
        _require((action == "start") == (revision == 1))
        _require(isinstance(changes, list))
        fields = []
        for change in changes:
            _require(isinstance(change, dict) and change.keys() == {"field", "approved", "current"})
            key = change["field"]
            _require(key in _FIELDS and key not in fields)
            value = change["current"]
            _require(type(value) is type(approved[key]) and value != approved[key])
            _require(type(change["approved"]) is type(approved[key]))
            _require(change["approved"] == approved[key])
            fields.append(key)
        _require(event["changed_fields"] == fields)
        if action == "activate":
            _require(previous == "ready" and not changes and status == "active")
        else:
            _require(action != "restore" or not changes)
            _require(status == ("paused" if changes else "ready"))
        previous = status
    _require(previous == payload["status"] and events[-1]["changes"] == payload["changes"])


def _validate(payload: dict, events: list, approval_key: str) -> None:
    _require(payload.keys() == {*_SNAPSHOT, "kind", "event_count", "chain_tip"})
    _require(payload["kind"] == _KIND and payload["signature_valid"] is True)
    _require(isinstance(payload["publisher_id"], str) and bool(payload["publisher_id"].strip()))
    _require(type(payload["event_count"]) is int and type(payload["revision"]) is int)
    _require(payload["event_count"] == payload["revision"] == len(events) > 0)
    _require(verify_manifest(payload["manifest"], approval_key))
    approved, current = payload["approved"], payload["current"]
    _validate_ad(approved)
    _validate_ad(current)
    signed = payload["manifest"]["payload"]
    _require(all(approved[k] == signed[k] for k in approved if k != "copy"))
    changes = [
        {"field": k, "approved": approved[k], "current": current[k]}
        for k in _FIELDS
        if approved[k] != current[k]
    ]
    _require(
        isinstance(payload["changes"], list) and canonical(payload["changes"]) == canonical(changes)
    )
    _require(payload["matched"] is (not changes))
    _validate_history(payload, events)


class Witness:
    """One process-local observer, separate from the campaign approval signer."""

    def __init__(self):
        self._key = Ed25519PrivateKey.generate()

    @property
    def public_key(self) -> str:
        return self._key.public_key().public_bytes_raw().hex()

    def issue(self, state: dict) -> dict:
        """Sign only the allowlisted fields from an internally read engine snapshot."""
        try:
            payload = deepcopy({name: state[name] for name in _SNAPSHOT})
            events = deepcopy(state["events"])
            _require(isinstance(events, list) and bool(events))
            links = _chain(events)
            payload.update(kind=_KIND, event_count=len(events), chain_tip=links[-1]["hash"])
            approval_key = payload["manifest"]["public_key"]
            _require(_hex(approval_key, 32).hex() != self.public_key)
            _validate(payload, events, approval_key)
            body = canonical({"payload": payload, "events": links})
            session = state.get("session_id")
            if session:
                _require(isinstance(session, str) and session.encode() not in body)
            _require(len(body) + 512 < _LIMIT and not _SECRET.search(body))
            return {
                "payload": payload,
                "events": links,
                "public_key": self.public_key,
                "signature": self._key.sign(canonical(payload)).hex(),
            }
        except _INVALID:
            raise ValueError("Cannot attest this publisher snapshot.") from None


def verify(bundle: object, *, public_key: str, approval_key: str) -> bool:
    """Both independent public keys are mandatory. A valid paused proof is still paused."""
    try:
        _require(
            isinstance(bundle, dict)
            and bundle.keys() == {"payload", "events", "public_key", "signature"}
        )
        key = _hex(public_key, 32)
        _require(key != _hex(approval_key, 32) and key.hex() == bundle["public_key"])
        payload, links = bundle["payload"], bundle["events"]
        _require(isinstance(payload, dict) and isinstance(links, list) and bool(links))
        signature = _hex(bundle["signature"], 64)
        _require(signature.hex() == bundle["signature"])
        Ed25519PublicKey.from_public_bytes(key).verify(signature, canonical(payload))
        events = [link["event"] for link in links]
        rebuilt = _chain(events)
        _require(
            canonical(links) == canonical(rebuilt) and payload["chain_tip"] == rebuilt[-1]["hash"]
        )
        _validate(payload, events, approval_key)
    except _INVALID:
        return False
    return True


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Supply a JSON file, --public-key and --approval-key.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="Verify a signed publisher snapshot offline.", allow_abbrev=False)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--public-key", required=True, help="Trusted witness key in hex")
    parser.add_argument("--approval-key", required=True, help="Trusted approval key in hex")
    args = parser.parse_args(argv)
    try:
        _require(args.bundle.is_file())
        with args.bundle.open("rb") as source:
            raw = source.read(_LIMIT + 1)
        _require(len(raw) <= _LIMIT)
        bundle = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        _require(verify(bundle, public_key=args.public_key, approval_key=args.approval_key))
    except OSError, ValueError, RecursionError:
        print(_ERROR, file=sys.stderr)
        return 1
    print(
        f"Verified both signatures and event history. Recorded status · {bundle['payload']['status']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
