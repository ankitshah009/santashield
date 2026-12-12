"""Verify ten synthetic ad exports against a single locally signed clearance."""

import base64
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from santashield.ad_signer import sign_manifest
from santashield.providers import Providers
from santashield.verify import _unique
from scripts.verify_launch import check_launch

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "campaign"
REPORT = ROOT / "artifacts" / "campaign-drill.md"
CASES = (
    ("Original approved export", "original", None),
    ("Renamed creative, identical bytes", "rename", None),
    ("Budget increased from $5,000 to $50,000", "budget_cents", 5_000_000),
    ("Added “Guaranteed delivery by Christmas.”", "copy", None),
    ("Replaced the approved creative with a different PNG", "creative", None),
    ("Changed the landing page", "destination", "https://evergreen.example/other"),
    ("Switched the ad account", "ad_account", "Evergreen Canada"),
    ("Changed the market to Canada", "market", "CA"),
    ("Changed the platform to TikTok", "platform", "tiktok"),
    ("Changed one digit of the evaluation ID", "evaluation_id", "eval_demo_1226"),
)


def run_case(case: tuple, manifest: Path, pin: str) -> tuple[str, str, str, str, bool]:
    label, field, change = case
    creative = SAMPLE / "creative.png"
    copy = SAMPLE / "copy.txt"
    settings = SAMPLE / "launch.json"
    expected = []
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        if field == "rename":
            creative = shutil.copyfile(creative, directory / "final-v2.png")
        elif field == "copy":
            modified = directory / "copy.txt"
            modified.write_bytes(copy.read_bytes() + b" Guaranteed delivery by Christmas.")
            copy = modified
            expected = ["Ad copy bytes differ from the clearance."]
        elif field == "creative":
            creative = directory / "creative.png"
            creative.write_bytes(
                base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                )
            )
            expected = ["Creative bytes differ from the clearance."]
        elif field != "original":
            values = json.loads(settings.read_bytes(), object_pairs_hook=_unique)
            values[field] = change
            settings = directory / "launch.json"
            settings.write_text(json.dumps(values), encoding="utf-8")
            expected = [f"Changed launch setting · {field}"]
        observed = check_launch(
            manifest, public_key=pin, creative=creative, copy=copy, settings=settings
        )
    return (
        label,
        "Block" if expected else "Pass",
        "Block" if observed else "Pass",
        " ".join(observed) or "All fields match.",
        observed == expected,
    )


def main() -> int:
    reference = json.loads((SAMPLE / "clearance.json").read_bytes(), object_pairs_hook=_unique)
    if reference["approval"]["budget_cents"] != 500_000:
        raise ValueError("This drill requires the bundled $5,000 campaign.")
    # Never inherit a live signing mode from the demo server's environment.
    with patch.dict(os.environ, SANTASHIELD_ANALYST="local", SANTASHIELD_VAULT="local"):
        signer = Providers()
    payload = {
        **reference["data"],
        **reference["approval"],
        "kind": "ad-clearance-v1",
        "signed_at": datetime.now(UTC).isoformat(),
    }
    receipt = sign_manifest(payload, signer, confirmed=True)
    with TemporaryDirectory() as temp:
        manifest = Path(temp) / "manifest.json"
        manifest.write_text(json.dumps(receipt), encoding="utf-8")
        with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
            results = list(
                pool.map(lambda case: run_case(case, manifest, signer.public_key), CASES)
            )

    matches = sum(row[-1] for row in results)
    rows = "\n".join(
        f"| {label} | {expected} | {observed} | {reason} |"
        for label, expected, observed, reason, _ in results
    )
    report = f"""# Can a changed ad pass the final check?

**{matches} of {len(results)} exports matched the expected decision and reason.**
Two controls kept the approved bytes and settings. Each of the other eight
exports changed one item after approval.

| Synthetic export | Expected | Observed | Verifier finding |
| --- | --- | --- | --- |
{rows}

The drill signs the sample clearance once with a temporary local Ed25519 key.
The offline verifier pins the signer’s public key and checks the final files
and launch settings. A filename change leaves the content hash intact.

This synthetic drill made no API calls, published no ads and spent no money.
The budget example illustrates a mismatch. It measures no real savings.

Reproduce with `uv run --python 3.14 python -m scripts.campaign_drill`.
"""
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(report, encoding="utf-8")
    print(f"{matches}/{len(results)} cases matched · {REPORT.relative_to(ROOT)}")
    return int(matches != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
