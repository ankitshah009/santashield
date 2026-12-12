"""Offline Ed25519 receipt verifier. A pinned public key identifies the signer."""

import argparse
import json
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

_TEXT = {"session_id", "shipment", "supplier", "account", "signed_at"}
_TOTALS = {"quantity", "amount_cents"}


def canonical(payload: dict) -> bytes:
    """Return the exact bytes signed by the sandbox executor."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def _hex(value: object, size: int) -> bytes:
    if not isinstance(value, str) or len(value) != 2 * size:
        raise ValueError("Incorrect hex length")
    decoded = bytes.fromhex(value)
    if len(decoded) != size:
        raise ValueError("Invalid hex encoding")
    return decoded


def verify_receipt(receipt: object, public_key: str | None = None) -> bool:
    """Check the signed fields and optionally require an independently supplied key."""
    if not isinstance(receipt, dict) or receipt.keys() != {"payload", "signature", "public_key"}:
        return False
    payload = receipt["payload"]
    if not isinstance(payload, dict) or payload.keys() != _TEXT | _TOTALS:
        return False
    if any(not isinstance(payload[k], str) or not payload[k].strip() for k in _TEXT):
        return False
    if any(type(payload[k]) is not int or payload[k] <= 0 for k in _TOTALS):
        return False
    try:
        key = _hex(receipt["public_key"], 32)
        if public_key is not None and key != _hex(public_key, 32):
            return False
        signature = _hex(receipt["signature"], 64)
        Ed25519PublicKey.from_public_bytes(key).verify(signature, canonical(payload))
    except InvalidSignature, ValueError:
        return False
    return True


def _unique(pairs: list[tuple[str, object]]) -> dict:
    # Reject ambiguous JSON before canonicalization discards a duplicate value.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate receipt field")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", help="Path to receipt JSON, or - for standard input")
    parser.add_argument("--public-key", help="Pin a trusted 32-byte Ed25519 public key in hex")
    args = parser.parse_args(argv)
    try:
        if args.receipt == "-":
            raw = sys.stdin.read(65_537)
        else:
            with Path(args.receipt).open(encoding="utf-8") as source:
                raw = source.read(65_537)
        if len(raw) > 65_536:
            raise ValueError("Receipt too large")
        receipt = json.loads(raw, object_pairs_hook=_unique)
    except OSError, ValueError, RecursionError:
        print("Invalid receipt. Could not read unambiguous JSON.", file=sys.stderr)
        return 1
    if not verify_receipt(receipt, args.public_key):
        print("Invalid receipt. Check its fields, signature and public key.", file=sys.stderr)
        return 1
    if args.public_key is None:
        print("Valid signature. Integrity only. The signing key came from the receipt.")
    else:
        print("Valid signature verified with the pinned public key.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
