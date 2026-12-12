"""Seeded publisher state transitions, competing activations and proof checks, all local."""

import hashlib
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from random import Random
from threading import Barrier

from preview.engine import DEMO_PIN, Engine
from preview.proof import Witness, verify

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "artifacts" / "publisher-drill.md"
SEED = 20261212
CAMPAIGNS = 32


def _reference() -> dict:
    """Build the expected ad independently of the engine's approval and change list."""
    sample = ROOT / "examples" / "campaign"
    settings = json.loads((sample / "launch.json").read_bytes())
    copy = (sample / "copy.txt").read_bytes()
    if settings["budget_cents"] != 500_000:
        raise ValueError("Expected the $5,000 sample.")
    return settings | {
        "copy": copy.decode("utf-8"),
        "copy_sha256": hashlib.sha256(copy).hexdigest(),
        "creative_sha256": hashlib.sha256((sample / "creative.png").read_bytes()).hexdigest(),
    }


def _edits(approved: dict, rng: Random) -> list[tuple[str, dict]]:
    options = {
        "budget_cents": [approved["budget_cents"] + n for n in (-1, 1, -10_000, 450_000)],
        "copy": [approved["copy"] + extra for extra in ("\n", " 🎁", " Guaranteed by Christmas.")],
        "destination": [
            approved["destination"] + f"?offer={n}" for n in rng.sample(range(1000), 2)
        ],
        "market": ["CA", "GB", "AU"],
        "ad_account": [f"Evergreen Partner {n}" for n in rng.sample(range(1, 50), 2)],
    }
    # Distinct values keep every field in the batch meaningful in either edit order.
    edits, batch = [], {}
    for key, values in options.items():
        first, batch[key] = rng.sample(values, 2)
        edits.append((f"Edit {key.replace('_', ' ')}", {key: first}))
    edits.append(("Edit multiple fields", dict(rng.sample(list(batch.items()), rng.randint(2, 5)))))
    rng.shuffle(edits)
    return edits


class Scenario:
    def __init__(self, index: int, engine: Engine, witness: Witness, approved: dict):
        self.index = index
        self.rng = Random(SEED + index)
        self.engine = engine
        self.witness = witness
        self.approved = approved
        self.current = approved | {"budget_cents": 5_000_000}
        self.revision = 0
        self.barrier = Barrier(2, timeout=15)
        self.checks = Counter()

    def check(self, label: str, passed: bool) -> None:
        if not passed:
            raise ValueError(f"Campaign {self.index + 1} failed · {label}")
        self.checks[label] += 1

    def observe(self, label: str, state: dict, action: str) -> None:
        self.revision += 1
        self.current["copy_sha256"] = hashlib.sha256(self.current["copy"].encode()).hexdigest()
        differences = {
            k: (value, self.current[k])
            for k, value in self.approved.items()
            if k != "copy_sha256" and value != self.current[k]
        }
        expected = "paused" if differences else "active" if action == "activate" else "ready"
        observed = {c["field"]: (c["approved"], c["current"]) for c in state["changes"]}
        self.check(
            label,
            state["status"] == expected
            and state["matched"] is (not differences)
            and state["signature_valid"] is True
            and state["approved"] == self.approved
            and state["current"] == self.current
            and state["publisher_id"] == self.publisher
            and state["revision"] == len(state["events"]) == self.revision
            and state["events"][-1]["action"] == action
            and state["events"][-1]["status"] == expected
            and observed == differences
            and len(state["changes"]) == len(differences)
            and self.engine.read(self.session) == state,
        )
        self.state = state

    def denied(self, label: str, stale: bool = False) -> None:
        revision = self.ready_revision if stale else self.revision
        try:
            self.engine.act(self.session, revision, "activate")
        except RuntimeError as error:
            reason = "Stale publisher revision." if stale else "Only an exact, inactive match"
            self.check(
                label,
                str(error).startswith(reason) and self.engine.read(self.session) == self.state,
            )
        else:
            self.check(label, False)

    def prepare(self) -> None:
        start = self.engine.start()
        self.session = start["session_id"]
        self.publisher = start["publisher_id"]
        self.observe("Initial tenfold budget paused", start, "start")
        self.denied("Refused activation with mismatches")
        restored = self.engine.act(self.session, self.revision, "restore")
        self.current = self.approved.copy()
        self.observe("Restore stayed inactive", restored, "restore")
        self.ready_revision = self.revision

    def activate(self) -> dict | None:
        self.barrier.wait()
        try:
            return self.engine.act(self.session, self.ready_revision, "activate")
        except RuntimeError as error:
            if not str(error).startswith("Stale publisher revision."):
                raise
            return None

    def proof(self) -> None:
        bundle = self.witness.issue(self.state)
        keys = {"public_key": self.witness.public_key, "approval_key": DEMO_PIN}
        self.check(f"Verified {self.state['status']} proof", verify(bundle, **keys))
        events = bundle["events"]
        match self.index % 4:
            case 0:
                label = "Reject changed snapshot"
                bundle["payload"]["current"]["budget_cents"] += 1
            case 1:
                label = "Reject changed event"
                self.rng.choice(events)["event"]["detail"] += "!"
            case 2:
                label = "Reject reordered history"
                events[0], events[1] = events[1], events[0]
            case _:
                label = "Reject truncated history"
                events.pop()
        self.check(label, not verify(bundle, **keys))

    def finish(self, outcomes: list) -> None:
        winners = [state for state in outcomes if state is not None]
        if len(winners) != 1:
            raise ValueError("Exactly one activation must consume a ready revision.")
        self.observe("One winner and one stale refusal per race", winners[0], "activate")
        self.denied("Refused repeat activation while active")
        if self.index % 3 == 0:
            self.proof()
        for label, values in _edits(self.approved, self.rng):
            edited = self.engine.act(self.session, self.revision, "edit", values.copy())
            self.current.update(values)
            self.observe(label, edited, "edit")
        self.denied("Refused activation with mismatches")
        if self.index % 3 == 1:
            self.proof()
        # Recreate the original manually. An old ready revision must still fail
        # even though the copy, launch settings and status look identical again.
        manual = {
            k: self.approved[k]
            for k in ("copy", "market", "ad_account", "destination", "budget_cents")
        }
        exact = self.engine.act(self.session, self.revision, "edit", manual.copy())
        self.current.update(manual)
        self.observe("Exact manual edit stayed inactive", exact, "edit")
        self.denied("Refused old revision after exact restoration", stale=True)
        if self.index % 3 == 2:
            self.proof()


def run() -> Counter:
    approved = _reference()
    witness = Witness()
    engine = Engine()
    try:
        cases = [Scenario(i, engine, witness, approved) for i in range(CAMPAIGNS)]
        # Queue adjacent pairs from the main thread. Each barrier has two workers
        # available without workers having to submit or wait for nested futures.
        with ThreadPoolExecutor(max_workers=max(2, os.process_cpu_count() or 1)) as pool:
            list(pool.map(Scenario.prepare, cases))
            if len({case.publisher for case in cases}) != CAMPAIGNS:
                raise ValueError("Publisher IDs must be distinct.")
            attempts = list(pool.map(Scenario.activate, [case for case in cases for _ in range(2)]))
            pairs = [attempts[i : i + 2] for i in range(0, len(attempts), 2)]
            list(pool.map(Scenario.finish, cases, pairs))
        counts = Counter()
        for case in cases:
            counts.update(case.checks)
        if counts.total() != 16 * CAMPAIGNS:
            raise ValueError("Incomplete scenario coverage.")
        return counts
    finally:
        engine.close()


def main() -> int:
    REPORT.parent.mkdir(exist_ok=True)
    try:
        counts = run()
    except Exception:
        REPORT.write_text("# Publisher drill failed\n\nDiscard any earlier pass report.\n")
        raise
    rows = "\n".join(f"| {label} | {count} |" for label, count in sorted(counts.items()))
    REPORT.write_text(
        f"""# Can two buyers activate the same ad revision?

**{counts.total()} checks passed across {CAMPAIGNS} simulated campaigns.** Each began with
the same approved $5,000 holiday ad and a saved $50,000 budget. Each pair of concurrent
activation requests had one winner. Replaying that revision after restoring the exact
ad also failed.

| Expected outcome | Observed passes |
| --- | ---: |
{rows}

Each row counts decisions, with one check per race pair. For each successful transition,
the drill compares a fresh publisher read with expected settings, file hashes, differences,
revision and activation status. The expected state comes from the sample files and requested
edits. Each campaign exports one signed proof and tests one altered copy.

Seed `{SEED}` fixes the generated edits and their order. IDs, timestamps, temporary witness
keys and thread scheduling vary. This is one local SQLite simulation with serialized writes.
It measures neither production throughput nor prevented spend. A valid historical proof
alone cannot establish freshness. There were no external API calls or ad purchases.

Reproduce with `uv run --python 3.14 python -m scripts.preview_drill`.
""",
        encoding="utf-8",
    )
    print(
        f"{counts.total()} checks passed across {CAMPAIGNS} campaigns · {REPORT.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
