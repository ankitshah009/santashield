"""Check final ad files and launch settings against a trusted signing key offline."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from santashield.ad_signer import verify_manifest
from santashield.verify import _unique

FIELDS = (
    "platform",
    "market",
    "destination",
    "ad_account",
    "budget_cents",
    "currency",
    "evaluation_id",
)


def _read(path: Path, limit: int) -> bytes:
    if not path.is_file():
        raise ValueError("Expected a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("Invalid file size")
    return data


def _reject_number(_: str) -> None:
    raise ValueError("Only integer numbers are accepted")


def _object(path: Path) -> dict:
    obj = json.loads(
        _read(path, 65_536).decode("utf-8"),
        object_pairs_hook=_unique,
        parse_float=_reject_number,
        parse_constant=_reject_number,
    )
    if not isinstance(obj, dict):
        raise TypeError("Expected an object")
    return obj


def check_launch(
    receipt: Path, *, public_key: str, creative: Path, copy: Path, settings: Path
) -> list[str]:
    """Return only fixed failure reasons. Never obtain the trusted pin from the receipt."""
    try:
        manifest = _object(receipt)
    except OSError, ValueError, TypeError, RecursionError:
        return ["Cannot read the manifest as unambiguous UTF-8 JSON."]
    if not public_key or not verify_manifest(manifest, public_key):
        return ["Invalid clearance, signature or trusted public key."]
    if any(manifest[k] != manifest[k].lower() for k in ("public_key", "signature")):
        return ["Manifest key and signature must use lowercase hex."]
    approved = manifest["payload"]
    try:
        launch = _object(settings)
    except OSError, ValueError, TypeError, RecursionError:
        return ["Invalid launch settings. Use unambiguous UTF-8 JSON with integer cents."]
    if launch.keys() != set(FIELDS):
        return ["Launch settings have missing or unexpected fields."]

    problems = []
    for field in FIELDS:
        # JSON true and 1 compare equal in Python. A launch must preserve the exact type.
        if type(launch[field]) is not type(approved[field]) or launch[field] != approved[field]:
            problems.append(f"Changed launch setting · {field}")
    try:
        if not creative.is_file():
            raise ValueError("Expected a regular file")
        with creative.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != approved["creative_sha256"]:
                problems.append("Creative bytes differ from the clearance.")
    except OSError, ValueError:
        problems.append("Cannot read creative file.")
    try:
        # Validate the same character limit as the proposal. Hash the untouched bytes,
        # preserving line endings, trailing spaces, a BOM and Unicode composition.
        raw = _read(copy, 40_000)
        if len(raw.decode("utf-8")) > 10_000:
            raise ValueError("Copy too long")
        if hashlib.sha256(raw).hexdigest() != approved["copy_sha256"]:
            problems.append("Ad copy bytes differ from the clearance.")
    except OSError, ValueError:
        problems.append("Cannot read valid UTF-8 ad copy within the 10,000 character limit.")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("receipt", type=Path, help="Signed ad clearance JSON")
    parser.add_argument(
        "--public-key", required=True, help="Independently trusted Ed25519 key in hex"
    )
    parser.add_argument("--creative", type=Path, required=True, help="Final creative file")
    parser.add_argument("--copy", type=Path, required=True, help="Final UTF-8 ad copy file")
    parser.add_argument("--settings", type=Path, required=True, help="Final launch settings JSON")
    args = parser.parse_args(argv)
    problems = check_launch(**vars(args))
    if problems:
        for reason in problems:
            print(f"BLOCK · {reason}", file=sys.stderr)
        return 1
    print("PASS · Creative, copy and launch settings match the pinned clearance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
