"""Exercise the real local reservation and delivery stores with competing processes."""

import json
import math
import multiprocessing
import os
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory

from preview.engine import DEMO_PIN, HERE
from preview.exchange import Exchange, Issuer
from preview.ledger import Ledger
from preview.reconcile import compare

REPORT = HERE.parent / "artifacts" / "budget-drill.md"
POOL = "holiday-placements"
BIDS, CENTS, SEED = 256, 3_900, 20261212
CONTEXT = multiprocessing.get_context("spawn")
WORKERS = max(2, os.process_cpu_count() or 1)
EXIT_AFTER_DELIVERY = 75


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _initialize(root: Path, gate) -> None:
    global _ledger, _exchange, _gate
    _ledger = Ledger(root / "ledger.sqlite3")
    _exchange = Exchange(root / "exchange.sqlite3")
    _gate = gate


def _ready(_):
    _gate.wait(timeout=90)
    return os.getpid()


def _reserve(index):
    start = time.perf_counter_ns()
    row = _ledger.reserve(POOL, f"slot-{index}", f"Buyer {index % 16}", CENTS)
    return row, time.perf_counter_ns() - start


def _send(ticket):
    start = time.perf_counter_ns()
    receipt = _exchange.send(ticket)
    return receipt, time.perf_counter_ns() - start


def _crash(path, ticket):
    Exchange(path).send(ticket)
    os._exit(EXIT_AFTER_DELIVERY)  # No receipt returned to the controller.


def _lost_ack(path, ticket):
    worker = CONTEXT.Process(target=_crash, args=(path, ticket))
    worker.start()
    try:
        worker.join(timeout=60)
        require(worker.exitcode == EXIT_AFTER_DELIVERY, "Delivery interruption failed.")
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join()
        worker.close()


def _twice(pool, task, items):
    jobs = list(items) * 2
    Random(SEED).shuffle(jobs)
    started = time.perf_counter()
    results = list(pool.map(task, jobs))
    wall = time.perf_counter() - started
    elapsed = sorted(ns / 1e6 for _, ns in results)
    p95 = elapsed[math.ceil(0.95 * len(elapsed)) - 1]
    timing = f"{len(jobs)} | {median(elapsed):.2f} ms | {p95:.2f} ms | {wall:.2f} s"
    return [(job, row) for job, (row, _) in zip(jobs, results, strict=True)], timing


def _refused(reason, action, *args):
    try:
        action(*args)
    except RuntimeError as error:
        if reason in str(error):
            return
        raise
    raise RuntimeError(f"Expected a refusal for {reason}.")


def run(root: Path) -> str:
    ledger = Ledger(root / "ledger.sqlite3")
    path = root / "exchange.sqlite3"
    exchange = Exchange(path)
    issuer = Issuer()
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    approval = ledger.open(POOL, manifest, DEMO_PIN)
    exchange.register(POOL, manifest, DEMO_PIN, issuer.public_key)
    scope, cap = approval["scope"], approval["cap_cents"]
    require(cap == 500_000, "Expected the $5,000 sample approval.")
    wins, remaining = divmod(cap, CENTS)
    spend = cap - remaining

    def sign(order, ttl=120):
        return issuer.issue(POOL, scope, order["request_id"], order["agent"], order["cents"], ttl)

    with ProcessPoolExecutor(
        max_workers=WORKERS,
        mp_context=CONTEXT,
        initializer=_initialize,
        initargs=(root, CONTEXT.Barrier(WORKERS)),
    ) as pool:
        processes = set(pool.map(_ready, range(WORKERS)))
        require(len(processes) == WORKERS, "Worker startup incomplete.")
        bids, reservation_time = _twice(pool, _reserve, range(BIDS))
        snapshot = ledger.snapshot(POOL)
        stored = {order["request_id"]: order for order in snapshot["orders"]}
        require(len(stored) == len(snapshot["orders"]) == BIDS, "Duplicate orders.")
        require(all(stored[f"slot-{i}"] == row for i, row in bids), "Inconsistent bid retry.")
        counts = Counter(order["status"] for order in stored.values())
        require(counts == {"reserved": wins, "denied": BIDS - wins}, "Unexpected allocation.")
        require(
            snapshot["reserved_cents"] == spend and snapshot["available_cents"] == remaining,
            "Reservation cap mismatch.",
        )

        # Leave the last accepted placement for the process interruption.
        claims = [ledger.take(POOL, "coordinator", ttl=120) for _ in range(wins - 1)]
        require(all(claims), "Missing reservation.")
        sent, delivery_time = _twice(pool, _send, map(sign, claims))
        receipts = {t["payload"]["request_id"]: receipt for t, receipt in sent}
        require(len(receipts) == len(set(receipts.values())) == wins - 1, "Duplicate receipt.")
        require(
            all(receipts[t["payload"]["request_id"]] == value for t, value in sent),
            "Delivery retry changed the receipt.",
        )
        for order in claims:
            key = order["request_id"]
            ledger.settle(POOL, key, order["token"], receipts[key])

    interrupted = ledger.take(POOL, "interrupted", ttl=1)
    require(interrupted is not None, "No final order.")
    _lost_ack(path, sign(interrupted))
    # Reopen both stores, allowing the fresh reader to see only durable records.
    ledger, exchange = Ledger(ledger.path), Exchange(path)
    before = exchange.report(POOL)
    gap = compare(ledger.snapshot(POOL), before)
    require(
        gap["status"] == "pending"
        and gap["unacknowledged_cents"] == gap["difference_cents"] == CENTS,
        "Missing acknowledgement was not detected.",
    )
    end = time.monotonic() + 10
    while not (retry := ledger.take(POOL, "recovery", ttl=120)):
        require(time.monotonic() < end, "No replacement lease.")
        time.sleep(0.01)
    key = interrupted["request_id"]
    require(retry["request_id"] == key and retry["attempts"] == 2, "Wrong recovery order.")
    saved = exchange.send(sign(retry, ttl=90))
    _refused("superseded", ledger.settle, POOL, key, interrupted["token"], saved)
    ledger.settle(POOL, key, retry["token"], saved)
    require(before == exchange.report(POOL), "Redelivery caused a second delivery.")
    after = compare(ledger.snapshot(POOL), before)
    require(after["status"] == "balanced" and after["difference_cents"] == 0, "Unsettled balance.")
    require(after["committed_cents"] == spend and len(before["receipts"]) == wins, "Invalid spend.")

    _refused("Conflicting", exchange.send, sign(retry | {"cents": CENTS + 1}))
    _refused("budget", exchange.send, issuer.issue(POOL, scope, "extra", "Extra", remaining + 1))
    _refused("scope", exchange.send, issuer.issue(POOL, "a" * 64, "other", "Different ad", 1))
    late = issuer.issue(POOL, scope, "late", "Late buyer", 100)
    exchange.revoke(POOL)
    ledger.revoke(POOL)
    _refused("revoked", exchange.send, late)
    require(
        ledger.reserve(POOL, "late", "Late buyer", 100)["reason"] == "revoked", "Revocation failed."
    )
    final = exchange.report(POOL)
    require(final == before | {"revoked": True}, "Revocation changed deliveries.")
    require(compare(ledger.snapshot(POOL), final)["status"] == "balanced", "Final divergence.")
    return f"""# Can a lost reply double the ad spend?

**{wins} distinct placements, ${spend / 100:,.2f} delivered, $0.00 unexplained.**
The simulation used a signed $5,000 limit and {len(processes)} worker processes sharing two
independent SQLite files. Each of {BIDS} distinct ${CENTS / 100:.2f} bids was submitted twice.
The ledger reserved {wins} and denied {BIDS - wins}. Every repeat returned the same decision.

| Concurrent phase | Calls | Median | 95th percentile | Batch time |
| --- | ---: | ---: | ---: | ---: |
| Reserve | {reservation_time} |
| Deliver {wins - 1} placements twice each | {delivery_time} |

## Crash and recovery

A separate process committed the last receipt and exited before acknowledging it.
After reopening both stores, the exchange showed ${gap["delivered_cents"] / 100:,.2f} delivered
and the ledger showed ${gap["committed_cents"] / 100:,.2f} committed. Reconciliation flagged the
${gap["difference_cents"] / 100:.2f} gap. A new lease and fresh ticket recovered the same receipt.
The expired lease could not settle. The exchange still held exactly {wins} receipts.

The exchange also refused a conflicting retry, a different approval scope and an order
one cent above the remaining budget. With ${remaining / 100:.2f} still available, both stores
refused a new $1 placement after revocation, including a ticket signed beforehand.

## Reproduce

Run `uv run --python 3.14 python -m scripts.budget_drill` offline. Seed `{SEED}` fixes
submission order. Winning requests and timings depend on scheduling and disk speed.
Latency measures each store call inside its worker, including SQLite lock waits.
Batch time includes dispatch and replies. Both measurements exclude process startup,
ticket issuance, settlement and crash recovery. This is a single-host simulator with
serialized writes per file. No external APIs, real purchases or savings were involved.
"""


def main() -> None:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    try:
        with TemporaryDirectory() as directory:
            text = run(Path(directory))
    except Exception:
        REPORT.write_text("# Budget drill failed\n\nNo result was verified.\n")
        raise
    REPORT.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
