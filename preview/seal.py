"""Countersign a revoked, reconciled spending audit for finance.

The three independently trusted public keys authenticate a historical snapshot.
An offline signature cannot establish current account state or key storage location.
"""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from santashield.providers import ProviderError, Providers
from santashield.verify import _hex, _unique, canonical

from . import audit
from .engine import DEMO_PIN

KIND = "santashield-closeout-v1"
_LIMIT = 2 * 1024 * 1024
_INVALID = (
    InvalidSignature,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    RecursionError,
    OverflowError,
)


def _closed(record: object, auditor_key: str, approval_key: str) -> bool:
    try:
        auditor = _hex(auditor_key, 32).hex()
        approval = _hex(approval_key, 32).hex()
        if auditor == approval or not audit.verify(
            record, public_key=auditor, approval_key=approval
        ):
            return False
        balance = record["reconciliation"]
        exchange = record["exchange"]
        # The nested verifier independently reconciles every order and receipt.
        # A consistent but empty, interrupted or still-open audit is ineligible.
        return (
            record["phase"] == "revoked"
            and record["revoked"] is True
            and exchange["revoked"] is True
            and balance["status"] == "balanced"
            and balance["exceptions"] == []
            and balance["difference_cents"] == balance["unacknowledged_cents"] == 0
            and record["reserved_cents"] == 0
            and type(record["delivered_cents"]) is int
            and record["delivered_cents"] == record["committed_cents"] > 0
            and type(record["receipts"]) is int
            and record["receipts"] == len(exchange["receipts"]) > 0
            and all(order["status"] in {"committed", "denied"} for order in record["orders"])
            and datetime.fromisoformat(record["at"]).utcoffset() == timedelta(0)
        )
    except _INVALID:
        return False


def verify(bundle: object, *, auditor_key: str, signer_key: str, approval_key: str) -> bool:
    """Verify approval, audit, and finance signatures without any provider access."""
    try:
        if not isinstance(bundle, dict) or bundle.keys() != {
            "kind",
            "audit",
            "public_key",
            "signature",
        }:
            return False
        signer = _hex(signer_key, 32)
        if signer in {_hex(auditor_key, 32), _hex(approval_key, 32)}:
            return False
        if bundle["kind"] != KIND or bundle["public_key"] != signer.hex():
            return False
        signature = _hex(bundle["signature"], 64)
        if signature.hex() != bundle["signature"]:
            return False
        payload = canonical({"kind": KIND, "audit": bundle["audit"]})
        Ed25519PublicKey.from_public_bytes(signer).verify(signature, payload)
        return _closed(json.loads(payload)["audit"], auditor_key, approval_key)
    except _INVALID:
        return False


def seal(bundle: dict, *, auditor_key: str, provider: Providers) -> dict:
    """Check the exact snapshot before the single lazy vault unlock."""
    try:
        payload = canonical({"kind": KIND, "audit": bundle})
        if len(payload) > _LIMIT - 512:
            raise ValueError
        frozen = json.loads(payload, object_pairs_hook=_unique)
        if not _closed(frozen["audit"], auditor_key, DEMO_PIN):
            raise ValueError
    except _INVALID:
        raise ValueError("A complete, revoked and balanced signed audit is required.") from None
    if provider.vault_live is not True:
        raise ProviderError("Closeout requires the 1Password signer.")
    pin = provider.public_key
    try:
        signature = provider.sign(payload)
        result = frozen | {"public_key": provider.public_key, "signature": signature}
        if not verify(
            result,
            auditor_key=auditor_key,
            signer_key=pin or provider.public_key,
            approval_key=DEMO_PIN,
        ):
            raise ValueError
    except RuntimeError, OSError, ValueError, TypeError:
        raise ProviderError("Could not sign and verify this finance closeout.") from None
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", type=Path)
    parser.add_argument("--auditor-key", required=True)
    parser.add_argument("--signer-key", required=True)
    parser.add_argument("--approval-key", required=True)
    args = parser.parse_args(argv)
    try:
        if not args.file.is_file():
            raise ValueError
        with args.file.open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT or not verify(
            json.loads(raw.decode("utf-8"), object_pairs_hook=_unique),
            auditor_key=args.auditor_key,
            signer_key=args.signer_key,
            approval_key=args.approval_key,
        ):
            raise ValueError
    except OSError, ValueError, RecursionError:
        print(
            "Invalid closeout. Check the file and all three trusted public keys.", file=sys.stderr
        )
        return 1
    print("Verified approval, audit and finance signatures. Budget revoked and balanced.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
