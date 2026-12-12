"""Run independent buyers against one signed approval in a local simulation.

Each run gets a fresh sandbox. Only the trusted coordinator can register a pool,
issue tickets or revoke authority. A production registration service would have
to map a customer's canonical approval identity to ONE pool across all retries.
These trusted local processes share a user account, not an OS security boundary.
"""

import json
import os
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from santashield.verify import _unique

from .engine import DEMO_PIN
from .exchange import Exchange, Issuer
from .ledger import Ledger
from .reconcile import compare
from .worker import LOST_ACK

ROOT = Path(__file__).resolve().parent
AGENTS = ("Prospecting", "Retargeting", "Gift guide", "Last call")


def _issuer(root: Path) -> Issuer:
    # Publish a complete local seed atomically even if both preview servers
    # start at once. The seed is never an argument, an env var or a ticket field.
    path = root / "issuer.seed"
    if not path.exists():
        with NamedTemporaryFile(dir=root) as private:
            private.write(secrets.token_bytes(32))
            private.flush()
            os.fsync(private.fileno())
            try:
                os.link(private.name, path)
            except FileExistsError:
                pass
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise RuntimeError("The local issuer must be a private file.")
    return Issuer(path.read_bytes())


def _worker(task: dict):
    keep = ("PATH", "HOME", "LANG", "USER", "TMPDIR", "UV_CACHE_DIR", "UV_PROJECT_ENVIRONMENT")
    result = subprocess.run(
        [
            "uv",
            "run",
            "--python",
            "3.14",
            "--no-sync",
            "--offline",
            "--no-env-file",
            "python",
            "-m",
            "preview.worker",
        ],
        input=json.dumps(task),
        check=False,
        cwd=ROOT.parent,
        env={k: os.environ[k] for k in keep if k in os.environ},
        capture_output=True,
        text=True,
        timeout=20,
    )
    if task.get("lose_ack"):
        if result.returncode != LOST_ACK or result.stdout:
            raise RuntimeError("Delivery interruption could not be confirmed.")
        return None
    if result.returncode:
        raise RuntimeError("Worker failed. Check the local environment.")
    return json.loads(result.stdout)


class BudgetDemo:
    def __init__(self, root: Path):
        self.root = root.absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.issuer = _issuer(self.root)
        self.ledger = Ledger(self.root / "ledger.sqlite3")
        self.exchange_path = self.root / "exchange.sqlite3"
        self.exchange = Exchange(self.exchange_path)
        self.manifest = json.loads((ROOT / "manifest.json").read_bytes(), object_pairs_hook=_unique)

    def _deliver(self, pool: str, *, interrupt: bool = False) -> None:
        until = time.monotonic() + 2
        while True:
            order = self.ledger.take(pool, secrets.token_hex(8), ttl=0.6 if interrupt else 25)
            if order:
                break
            if time.monotonic() > until:
                raise RuntimeError("No eligible order.")
            time.sleep(0.025)
        request_id = order["request_id"]
        scope = self.ledger.snapshot(pool)["scope"]
        ticket = self.issuer.issue(pool, scope, request_id, order["agent"], order["cents"])
        receipt = _worker(
            {
                "op": "deliver",
                "path": str(self.exchange_path),
                "ticket": ticket,
                "lose_ack": interrupt,
            }
        )
        if not interrupt:
            # Never settle on a worker's uncorroborated acknowledgement.
            expected = {key: order[key] for key in ("agent", "cents", "request_id")}
            if (expected | {"receipt": receipt}) not in self.exchange.report(pool)["receipts"]:
                raise RuntimeError("Exchange did not confirm delivery.")
            self.ledger.settle(pool, request_id, order["token"], receipt)

    def result(self, pool: str) -> dict:
        snapshot = self.ledger.snapshot(pool)
        report = self.exchange.report(pool)
        reconciliation = compare(snapshot, report)
        if reconciliation["status"] == "diverged":
            raise RuntimeError("Budget and exchange records disagree.")
        if snapshot["revoked"]:
            phase = "revoked"
        elif snapshot["reserved_cents"]:
            phase = "interrupted"
        else:
            phase = "recovered"
        return snapshot | {
            "phase": phase,
            "processes": len(AGENTS),
            "manifest": self.manifest,
            "delivered_cents": report["delivered_cents"],
            "receipts": len(report["receipts"]),
            "exchange": report,
            "reconciliation": reconciliation,
        }

    def run(self) -> dict:
        pool = secrets.token_hex(16)
        self.ledger.open(pool, self.manifest, DEMO_PIN)
        self.exchange.register(pool, self.manifest, DEMO_PIN, self.issuer.public_key)
        with (
            TemporaryDirectory(dir=self.root) as gate,
            ThreadPoolExecutor(max_workers=len(AGENTS)) as workers,
        ):
            bids = [
                {
                    "op": "bid",
                    "path": str(self.ledger.path),
                    "gate": gate,
                    "id": f"buy-{i}",
                    "agent": name,
                    "pool": pool,
                    "cents": 200_000,
                    "count": len(AGENTS),
                }
                for i, name in enumerate(AGENTS)
            ]
            if len(set(workers.map(_worker, bids))) != len(AGENTS):
                raise RuntimeError("Bids require distinct worker processes.")
        self._deliver(pool)
        self._deliver(pool, interrupt=True)
        result = self.result(pool)
        if result["reconciliation"]["unacknowledged_cents"] != 200_000:
            raise RuntimeError("Missing exchange acknowledgement was not observed.")
        return result

    def recover(self, pool: str) -> dict:
        before = self.result(pool)
        if before["phase"] == "revoked":
            raise RuntimeError("Cannot resume a revoked approval.")
        if before["phase"] == "recovered":
            return before
        self._deliver(pool)
        after = self.result(pool)
        if after["exchange"] != before["exchange"] or after["phase"] != "recovered":
            raise RuntimeError("Retry changed the original deliveries.")
        return after

    def revoke(self, pool: str) -> dict:
        snapshot = self.ledger.snapshot(pool)
        if snapshot["reserved_cents"]:
            raise RuntimeError("Recover the demonstration's interrupted order first.")
        # Even an unused ticket signed before revocation is refused at delivery.
        probe = self.issuer.issue(pool, snapshot["scope"], "late", "Late request", 100)
        self.exchange.revoke(pool)
        self.ledger.revoke(pool)
        denied = self.ledger.reserve(pool, "late", "Late request", 100)
        if denied["reason"] != "revoked":
            raise RuntimeError("Unexpected authorization after revocation.")
        try:
            self.exchange.send(probe)
        except RuntimeError as exc:
            if str(exc) != "Exchange pool revoked.":
                raise
        else:
            raise RuntimeError("Exchange accepted a revoked ticket.")
        return self.result(pool)
