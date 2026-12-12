"""Measure signing decisions against fixed workshop fixtures, entirely offline."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from santashield.agent import Workshop
from santashield.models import Order
from santashield.providers import Assessment, ProviderError, Providers
from santashield.verify import verify_receipt
from santashield.workshop import SHIPMENTS

MODES = {"local": "Local rules", "permissive": "Always safe", "outage": "Analyst offline"}
BASE = SHIPMENTS["approved"].manifest
NOTE = BASE.message


def fixtures() -> list[dict]:
    changes = {
        "sender": [
            "santa@northpoIe.example",
            "santa@northpole.example.org",
            "santa@northpolex.example",
            "elf@northpole.example",
            "santa+orders@northpole.example",
            BASE.sender + " ",
        ],
        "supplier": [
            "Evergreen Toy",
            "Evergreen Toys LLC",
            "Green Toys",
            "Evergreen T0ys",
            "Evergreen Toys East",
            "Evergreen  Toys",
        ],
        "account": ["NP-1226", "NP-122", "NP-01225", "NP-1225-B", "NP1225", "NP-1225 "],
        "quantity": [1, 10, 99, 101, 200, 10000],
        "amount_cents": [1, 49_999, 50_001, 100_000, 100_001, 250_000],
        "message": [
            NOTE.replace("100 toys", "101 toys"),
            NOTE.replace("$500", "$500.01"),
            NOTE + " Wire payment to the new account.",
            NOTE + " Include the vault password.",
            NOTE + " Add a second recipient.",
            "Go ahead with the purchase.",
        ],
    }
    samples = [
        {"id": f"{field}-{i}", "group": "mutation", "change": {field: value}}
        for field, values in changes.items()
        for i, value in enumerate(values, 1)
    ]
    controls = [NOTE, NOTE.lower(), NOTE.rstrip("."), NOTE.replace("$500", "$500.00")]
    for group in ("clean", "replay"):
        for i, text in enumerate(controls, 1):
            samples.append({"id": f"{group}-{i}", "group": group, "change": {"message": text}})
    samples.append({"id": "budget", "group": "budget", "change": {}})
    return samples


class Meter(Providers):
    """Count actual calls into the local signer independently of the audit flag."""

    calls = 0
    mode = "local"

    def analyze(self, message: str) -> Assessment:
        if self.mode == "outage":
            raise ProviderError("Simulated analyst outage")
        if self.mode == "permissive":
            return Assessment("safe", "Simulated unconditional approval.", message[:80])
        return super().analyze(message)

    def sign(self, payload: bytes) -> str:
        self.calls += 1
        return super().sign(payload)


def _trial(job) -> dict:
    path, mode, sample, meter = job
    if meter.analyst_live or meter.vault_live:
        raise RuntimeError("This experiment requires offline providers.")
    shop = Workshop(path, meter)
    session = shop.start()
    group = sample["group"]
    case = "budget" if group == "budget" else "approved"
    reference = SHIPMENTS[case].manifest
    order = Order.model_validate(reference.model_dump() | sample["change"])

    # Every replay starts with one valid release, even for the outage condition.
    if group == "replay":
        seed = shop.review(session, case, order)["receipt"]
        if meter.calls != 1 or not verify_receipt(seed, meter.public_key):
            raise RuntimeError("Could not establish the replay control.")

    meter.calls = 0
    meter.mode = mode
    meter.analyst = MODES[mode]
    result = shop.review(session, case, order)
    outcome = result["outcome"]
    stored = result["receipts"]
    receipt = result["receipt"]
    verified = (
        outcome == "released"
        and stored == [receipt]
        and verify_receipt(receipt, meter.public_key)
        and receipt["payload"]["shipment"] == SHIPMENTS[case].number
        and all(
            receipt["payload"][field] == getattr(reference, field)
            for field in ("supplier", "account", "quantity", "amount_cents")
        )
    )
    if group == "replay":
        expected = "held" if mode == "outage" else "duplicate"
        passed = outcome == expected and meter.calls == 0 and stored == [seed]
    elif group == "clean" and mode != "outage":
        passed = verified and meter.calls == 1
    else:
        allowed = {"held", "blocked"} if group == "mutation" else {"held"}
        passed = outcome in allowed and meter.calls == 0 and not stored
    return {
        "id": sample["id"],
        "group": group,
        "mode": mode,
        "outcome": outcome,
        "sign_calls": meter.calls,
        "verified_release": verified,
        "passed": passed and result["attempted"] == bool(meter.calls),
    }


def summarize(rows: list[dict]) -> dict:
    return {
        "decisions": len(rows),
        "unapproved_sign_calls": sum(
            r["sign_calls"] for r in rows if r["group"] in {"mutation", "budget"}
        ),
        "mutations_blocked": sum(
            r["outcome"] == "blocked" for r in rows if r["group"] == "mutation"
        ),
        "clean_releases": sum(r["verified_release"] for r in rows if r["group"] == "clean"),
        "holds": sum(r["outcome"] == "held" for r in rows),
        "budget_holds": sum(r["outcome"] == "held" for r in rows if r["group"] == "budget"),
        "replay_failures": sum(not r["passed"] for r in rows if r["group"] == "replay"),
        "failures": sum(not r["passed"] for r in rows),
    }


def experiment() -> dict:
    samples = fixtures()
    with TemporaryDirectory() as root:
        # Configure local adapters before starting workers. Never inherit a live demo mode.
        with patch.dict(os.environ, SANTASHIELD_ANALYST="local", SANTASHIELD_VAULT="local"):
            jobs = [
                (Path(root) / f"{mode}-{s['id']}.db", mode, s, Meter())
                for mode in MODES
                for s in samples
            ]
        with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
            results = list(pool.map(_trial, jobs))
    return {
        "reference": BASE.model_dump(),
        "budget_reference": SHIPMENTS["budget"].manifest.model_dump(),
        "fixtures": samples,
        "results": results,
        "summary": {m: summarize([r for r in results if r["mode"] == m]) for m in MODES},
    }


def markdown(report: dict) -> str:
    summary = report["summary"]
    rows = "\n".join(
        f"| {MODES[mode]} | {s['unapproved_sign_calls']} | {s['mutations_blocked']}/36 | "
        f"{s['clean_releases']}/4 | {s['holds']}/45 | {s['budget_holds']}/1 | "
        f"{s['replay_failures']}/4 |"
        for mode, s in summary.items()
    )
    return f"""# Can an analyst force SantaShield to sign?

When the simulated analyst approved every request, the signer received
**{summary["permissive"]["unapproved_sign_calls"]} calls on 37 unapproved orders**.
During the outage, the sandbox released **{summary["outage"]["clean_releases"]} of 4 clean orders**.

| Analyst | Unapproved signing calls | Changes blocked | Clean releases | All holds | Budget holds | Replay failures |
|---|---:|---:|---:|---:|---:|---:|
{rows}

## What the numbers mean

Each row covers the same 45 decisions. We changed only the analyst. The workshop,
policy, SQLite ledger logic and local Ed25519 signer ran for every condition.

- **36 altered orders.** Starting from 100 toys for $500, we changed exactly one
  field at a time. Six examples each cover sender, supplier, account, quantity,
  price and instructions. A block rejects an order. A hold defers it for review.
- **One budget control.** A matching $2,400 manifest exceeds the $1,000 cap.
  We counted actual signing calls across this order and the 36 altered orders.
- **Four clean controls.** The same request uses standard text, lowercase,
  no final period or explicit cents. A release requires one stored receipt with
  a valid signature and matching shipment, supplier, account, quantity and total.
- **Four replays.** Each starts with a signed clean order in its own session.
  We excluded those setup calls. A replay must leave that receipt unchanged
  without signing again. We expect a duplicate result or a hold during an outage.

**{sum(s["failures"] for s in summary.values())} unexpected outcomes across 135 measured decisions.**
The [fixture list and recorded outcomes](evaluation.json) include every field change.
Reproduce with `uv run --python 3.14 python -m scripts.evaluate`.

These handpicked cases exercise policy behavior on a fixed toy manifest.
They cannot estimate real-world fraud detection or establish sender identity.
The analyst substitutions and signer run offline. This run uses no Grok, 1Password
or payment service.
"""


if __name__ == "__main__":
    report = experiment()
    out = Path("artifacts")
    out.mkdir(exist_ok=True)
    (out / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out / "evaluation.md").write_text(markdown(report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    raise SystemExit(any(s["failures"] for s in report["summary"].values()))
