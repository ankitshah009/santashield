"""Authorize one simulator revision using the operator's separate signing key.

The receipt covers a specific activation decision and its signed approval. It
does not establish that the publisher is still active or that a real ad ran.
Verify both trusted public keys independently of the downloaded file.
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from santashield.ad_signer import verify_manifest
from santashield.providers import ProviderError, Providers
from santashield.verify import _hex, _unique, canonical

KIND = "santashield-activation-v1"
_INVALID = (InvalidSignature, KeyError, TypeError, ValueError, OverflowError, RecursionError)


def _payload(manifest: dict, publisher: str, revision: int, signed_at: str) -> dict:
    if not re.fullmatch("SIM-[a-f0-9]{12}", publisher):
        raise ValueError("Invalid publisher identity.")
    if type(revision) is not int or not 0 < revision < 2**31 - 1:
        raise ValueError("Invalid publisher revision.")
    if datetime.fromisoformat(signed_at).utcoffset() != timedelta(0):
        raise ValueError("Invalid signing time.")
    approved = manifest["payload"]
    return {
        "kind": KIND,
        "action": "activate",
        "publisher_id": publisher,
        "revision": revision,
        "activation_revision": revision + 1,
        "manifest_sha256": hashlib.sha256(canonical(manifest)).hexdigest(),
        "evaluation_id": approved["evaluation_id"],
        "budget_cents": approved["budget_cents"],
        "currency": approved["currency"],
        "signed_at": signed_at,
    }


def verify(bundle: object, *, signer_key: str, approval_key: str) -> bool:
    """Verify the original approval and the operator's domain-separated authorization."""
    try:
        if not isinstance(bundle, dict) or bundle.keys() != {
            "payload",
            "manifest",
            "signature",
            "public_key",
        }:
            return False
        signer = _hex(signer_key, 32)
        approval = _hex(approval_key, 32)
        if signer == approval or signer.hex() != bundle["public_key"]:
            return False
        manifest = bundle["manifest"]
        if not verify_manifest(manifest, approval.hex()):
            return False
        payload = bundle["payload"]
        expected = _payload(
            manifest, payload["publisher_id"], payload["revision"], payload["signed_at"]
        )
        signature = _hex(bundle["signature"], 64)
        if canonical(expected) != canonical(payload) or signature.hex() != bundle["signature"]:
            return False
        Ed25519PublicKey.from_public_bytes(signer).verify(signature, canonical(expected))
    except _INVALID:
        return False
    return True


def issue(state: dict, *, provider: Providers, approval_key: str) -> dict:
    """Only pass a fresh, server-owned readback. Never accept a proposed payload."""
    try:
        manifest = json.loads(canonical(state["manifest"]), object_pairs_hook=_unique)
        if not verify_manifest(manifest, _hex(approval_key, 32).hex()):
            raise ValueError
        approved = {
            key: value
            for key, value in manifest["payload"].items()
            if key not in {"kind", "verdict", "signed_at"}
        }
        approved["copy"] = state["approved"]["copy"]
        if (
            state["status"] != "ready"
            or state["matched"] is not True
            or state["signature_valid"] is not True
            or state["changes"] != []
            or not isinstance(approved["copy"], str)
            or hashlib.sha256(approved["copy"].encode()).hexdigest() != approved["copy_sha256"]
            or canonical(approved) != canonical(state["approved"])
            or canonical(approved) != canonical(state["current"])
        ):
            raise ValueError
        payload = _payload(
            manifest, state["publisher_id"], state["revision"], datetime.now(UTC).isoformat()
        )
    except _INVALID:
        raise ValueError("Activation requires an exact, signed, inactive match.") from None

    if provider.vault_live is not True:
        raise ProviderError("Activation requires the configured 1Password signer.")
    try:
        pin = provider.public_key
        signature = provider.sign(canonical(payload))
        receipt = {
            "payload": payload,
            "manifest": manifest,
            "public_key": provider.public_key,
            "signature": signature,
        }
        if not verify(receipt, signer_key=pin or provider.public_key, approval_key=approval_key):
            raise ValueError
    except RuntimeError, OSError, ValueError, TypeError:
        raise ProviderError("Operator authorization failed.") from None
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", type=Path)
    parser.add_argument("--signer-key", required=True)
    parser.add_argument("--approval-key", required=True)
    args = parser.parse_args(argv)
    try:
        if not args.file.is_file():
            raise ValueError
        with args.file.open("rb") as stream:
            data = stream.read(65_537)
        if len(data) > 65_536 or not verify(
            json.loads(data.decode("utf-8"), object_pairs_hook=_unique),
            signer_key=args.signer_key,
            approval_key=args.approval_key,
        ):
            raise ValueError
    except OSError, ValueError, RecursionError:
        print("Invalid activation. Check the file and both trusted public keys.", file=sys.stderr)
        return 1
    print("Verified the signed approval and the simulator activation authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
