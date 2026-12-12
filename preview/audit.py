"""Verify a signed spending snapshot offline with independently pinned keys."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from santashield.ad_signer import verify_manifest
from santashield.verify import _hex, _unique, canonical

from .reconcile import compare

KIND = "santashield-budget-audit-v1"


def _check(data: dict, pin: str) -> bool:
    manifest = data["manifest"]
    report = data["exchange"]
    reconciliation = compare(data, report)
    phase = "interrupted" if data["reserved_cents"] else "recovered"
    if data["revoked"]:
        phase = "revoked"
    return (
        data["kind"] == KIND
        and verify_manifest(manifest, pin)
        and data["scope"] == hashlib.sha256(canonical(manifest)).hexdigest()
        and data["cap_cents"] == manifest["payload"]["budget_cents"]
        and data["delivered_cents"] == report["delivered_cents"]
        and data["receipts"] == len(report["receipts"])
        and data["phase"] == phase
        and reconciliation["status"] != "diverged"
        and canonical(data["reconciliation"]) == canonical(reconciliation)
    )


class Auditor:
    """The preview signs its own observations, never arbitrary submitted JSON."""

    def __init__(self):
        self._key = Ed25519PrivateKey.generate()
        self.public_key = self._key.public_key().public_bytes_raw().hex()

    def issue(self, state: dict) -> dict:
        from .engine import DEMO_PIN

        data = state | {
            "kind": KIND,
            "at": datetime.now(UTC).isoformat(),
            "public_key": self.public_key,
        }
        if not _check(data, DEMO_PIN):
            raise ValueError("Inconsistent budget records.")
        return data | {"signature": self._key.sign(canonical(data)).hex()}


def verify(bundle: object, *, public_key: str, approval_key: str) -> bool:
    try:
        if not isinstance(bundle, dict) or public_key == approval_key:
            return False
        data = bundle.copy()
        signature = _hex(data.pop("signature"), 64)
        key = Ed25519PublicKey.from_public_bytes(_hex(public_key, 32))
        key.verify(signature, canonical(data))
        return data["public_key"] == public_key and _check(data, approval_key)
    except InvalidSignature, KeyError, TypeError, ValueError, RecursionError, OverflowError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--public-key", required=True)
    parser.add_argument("--approval-key", required=True)
    args = parser.parse_args(argv)
    try:
        with args.bundle.open("rb") as file:
            raw = file.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError
        data = json.loads(raw.decode(), object_pairs_hook=_unique)
        if not verify(data, public_key=args.public_key, approval_key=args.approval_key):
            raise ValueError
    except OSError, ValueError, RecursionError:
        print("Invalid audit. Check the export and trusted keys.")
        return 1
    print("Verified budget snapshot.", data["phase"], data["reconciliation"]["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
