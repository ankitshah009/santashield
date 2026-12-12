"""Check one directory of campaign exports offline. Emit redacted JSON for CI."""

import argparse
import hashlib
import json
import os
import sqlite3
import stat
from collections import Counter
from contextlib import ExitStack, closing, nullcontext
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from santashield.ad_signer import verify_manifest
from santashield.verify import _hex
from scripts.verify_launch import FIELDS, _object, _read, check_launch

_REASONS = {
    **{f"Changed launch setting · {name}": f"changed_{name}" for name in FIELDS},
    "Creative bytes differ from the clearance.": "changed_creative",
    "Ad copy bytes differ from the clearance.": "changed_copy",
    "Cannot read valid UTF-8 ad copy within the 10,000 character limit.": "invalid_copy",
    "Invalid launch settings. Use unambiguous UTF-8 JSON with integer cents.": "invalid_settings",
    "Launch settings have missing or unexpected fields.": "invalid_settings",
    "Manifest key and signature must use lowercase hex.": "invalid_manifest_encoding",
}


def _directory(stack: ExitStack, name: str, parent: int | None = None) -> int:
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


class _Input:
    """The read-only subset of Path used by check_launch, backed by an open handle."""

    def __init__(self, stream: BinaryIO):
        self.stream = stream

    def is_file(self) -> bool:
        return True  # Only constructed from checked regular files or their frozen bytes.

    def open(self, mode: str):
        if mode != "rb":
            raise ValueError("Read only.")
        self.stream.seek(0)
        return nullcontext(self.stream)


def _file(stack: ExitStack, folder: int, name: str) -> _Input:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Expected an unlinked regular file.")
    return _Input(stack.enter_context(os.fdopen(fd, "rb", closefd=False)))


@dataclass
class _Review:
    signature: str | None = None
    evaluation: str | None = None
    content: bytes = b""
    cents: int = 0
    reasons: list[str] = field(default_factory=list)


def _review(root: int, name: str, pin: str) -> _Review:
    result = _Review()
    try:
        with ExitStack() as stack:
            folder = _directory(stack, name, root)
            # The duplicate check and the launch verifier see exactly the same approval.
            raw = _read(_file(stack, folder, "manifest.json"), 65_536)
            receipt = _Input(BytesIO(raw))
            manifest = _object(receipt)
            if not verify_manifest(manifest, pin):
                raise ValueError("Unverified approval.")
            result.signature = manifest["signature"].lower()
            result.evaluation = manifest["payload"]["evaluation_id"]
            result.cents = manifest["payload"]["budget_cents"]
            settings = _read(_file(stack, folder, "launch.json"), 65_536)
            problems = check_launch(
                receipt,
                public_key=pin,
                creative=_file(stack, folder, "creative.png"),
                copy=_file(stack, folder, "copy.txt"),
                settings=_Input(BytesIO(settings)),
            )
            # The verified manifest already binds the raw creative and copy digests.
            result.content = hashlib.sha256(raw).digest() + hashlib.sha256(settings).digest()
            # Never pass a dynamic string from an input or exception to CI logs.
            result.reasons.extend(
                _REASONS.get(problem, "verification_failed") for problem in problems
            )
    except OSError, ValueError, TypeError, RecursionError:
        result.reasons.append("invalid_export" if result.signature else "unverified_approval")
    return result


def _fingerprint(*parts: str) -> bytes:
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).digest()


def _registry_path(path: Path) -> Path:
    path = path.absolute()
    if path.parent.resolve(strict=True) != path.parent:
        raise ValueError("Use a physical registry directory.")
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            info = path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Use a dedicated registry file.")
    return path


def _claim(rows: list[_Review], pin: str, path: Path, batch_id: str) -> str:
    if any(row.reasons for row in rows):
        return "held"
    batch = _fingerprint("batch", batch_id)
    content = hashlib.sha256(b"".join(sorted(row.content for row in rows))).digest()
    keys = [
        (_fingerprint("clearance", pin, r.signature), _fingerprint("evaluation", pin, r.evaluation))
        for r in rows
    ]
    # Check and insert under one cross-process writer lock. Never claim part of a batch.
    with closing(sqlite3.connect(path, timeout=15, isolation_level=None)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            db.execute("""CREATE TABLE portfolio_batches (
                batch BLOB PRIMARY KEY, content BLOB NOT NULL) WITHOUT ROWID""")
            db.execute("""CREATE TABLE portfolio_claims (
                clearance BLOB PRIMARY KEY, evaluation BLOB NOT NULL UNIQUE) WITHOUT ROWID""")
        previous = db.execute(
            "SELECT content FROM portfolio_batches WHERE batch=?", (batch,)
        ).fetchone()
        if previous:
            if previous[0] == content:
                return "replayed"
            for row in rows:
                row.reasons.append("batch_id_conflict")
            return "held"
        for row, key in zip(rows, keys, strict=True):
            match = db.execute(
                """SELECT clearance, evaluation FROM portfolio_claims
                   WHERE clearance=? OR evaluation=?""",
                key,
            ).fetchone()
            if match:
                row.reasons.append(
                    "claimed_clearance" if match[0] == key[0] else "claimed_evaluation_id"
                )
        if any(row.reasons for row in rows):
            return "held"
        db.execute("INSERT INTO portfolio_batches VALUES (?,?)", (batch, content))
        db.executemany("INSERT INTO portfolio_claims VALUES (?,?)", keys)
        return "claimed"


def check_portfolio(
    root: Path, public_key: str, *, registry: Path | None = None, batch_id: str | None = None
) -> dict:
    """Read immediate subdirectories in bytewise filename order. Hold every duplicate."""
    pin = _hex(public_key, 32).hex()
    if (registry is None) != (batch_id is None):
        raise ValueError("Supply both registry and batch ID.")
    if registry is not None:
        if (
            not isinstance(batch_id, str)
            or not 1 <= len(batch_id) <= 128
            or (batch_id != batch_id.strip() or not batch_id.isprintable())
        ):
            raise ValueError("Invalid batch ID.")
        registry = _registry_path(registry)
    with ExitStack() as stack:
        # Resolve each component relative to an already-open directory, never via a symlink.
        folder = None
        for part in root.absolute().parts:
            folder = _directory(stack, part, folder)
        rows = [
            _review(folder, name, pin)
            for name in sorted(os.listdir(folder), key=os.fsencode)
            if not stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode)
        ]
    if not rows:
        raise ValueError("Expected at least one campaign directory.")

    signatures = Counter(r.signature for r in rows if r.signature)
    evaluations = Counter(r.evaluation for r in rows if r.evaluation)
    for row in rows:
        if signatures[row.signature] > 1:
            row.reasons.append("reused_clearance")
        if evaluations[row.evaluation] > 1:
            row.reasons.append("reused_evaluation_id")

    claim = _claim(rows, pin, registry, batch_id) if registry is not None else None
    ready = ready_cents = 0
    held_budgets = {}
    exports = []
    for index, row in enumerate(rows, 1):
        if claim == "held" and not row.reasons:
            row.reasons.append("batch_held")
        if not row.reasons:
            ready += 1
            ready_cents += row.cents
        elif row.signature:
            held_budgets[row.signature] = row.cents
        exports.append(
            {"index": index, "status": "held" if row.reasons else "ready", "reasons": row.reasons}
        )
    return {
        **({"claim": claim} if claim else {}),
        "total": len(rows),
        "ready": ready,
        "held": len(rows) - ready,
        "ready_cents": ready_cents,
        "held_cents": sum(held_budgets.values()),
        "unverified": sum(r.signature is None for r in rows),
        "reused_clearances": sum(n > 1 for n in signatures.values()),
        "reused_evaluations": sum(n > 1 for n in evaluations.values()),
        "exports": exports,
    }


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("Invalid arguments.")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="Parent directory of campaign exports")
    parser.add_argument(
        "--public-key", required=True, help="Independently trusted Ed25519 key in hex"
    )
    parser.add_argument(
        "--registry", type=Path, help="Opt in to a persistent local SQLite claim registry"
    )
    parser.add_argument("--batch-id", help="Stable upload attempt ID, requires --registry")
    try:
        args = parser.parse_args(argv)
        report = check_portfolio(**vars(args))
    except OSError, ValueError, sqlite3.Error:
        print(json.dumps({"error": "invalid_input"}))
        return 2
    print(json.dumps(report, separators=(",", ":")))
    return int(report["held"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
