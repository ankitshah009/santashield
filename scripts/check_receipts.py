"""Cross-check the operator's browser verifier with real Python exports and ephemeral test keys."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import activation, audit, proof, seal
from preview.engine import DEMO_PIN, Engine
from preview.race import BudgetDemo
from santashield.verify import canonical

SITE = Path(__file__).resolve().parents[1] / "site"
RUN = """
const {verifyReceipt} = require(process.argv[1])
const {raw, kind, pins} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'))
verifyReceipt(new Blob([raw]), kind, pins).then(
  result => console.log(JSON.stringify(result)),
  () => console.log('null')
)
"""


class TestSigner:
    """Emulate the signing interface without looking up any credentials."""

    vault_live = True

    def __init__(self):
        self._key = Ed25519PrivateKey.generate()
        self.public_key = self._key.public_key().public_bytes_raw().hex()

    def sign(self, value):
        return self._key.sign(value).hex()


def exports(root: Path):
    operator, finance = TestSigner(), TestSigner()
    with closing(Engine()) as db:
        session = db.start()["session_id"]
        ready = db.act(session, 1, "restore")
        receipt = activation.issue(ready, provider=operator, approval_key=DEMO_PIN)
        assert activation.verify(receipt, signer_key=operator.public_key, approval_key=DEMO_PIN)
        yield "activation", receipt, {"signer": operator.public_key}, "$5,000"
        stale = deepcopy(receipt)
        stale["payload"]["activation_revision"] += 1
        stale["signature"] = operator.sign(canonical(stale["payload"]))
        yield "activation", stale, {"signer": operator.public_key}, None

        witness = proof.Witness()
        db.act(session, 2, "activate", authorization=(receipt, operator.public_key))
        paused = db.act(
            session, 3, "edit", {"copy": 'Winter "sale" 🎄 — 東京', "budget_cents": 729913}
        )
        evidence = witness.issue(paused)
        assert proof.verify(evidence, public_key=witness.public_key, approval_key=DEMO_PIN)
        yield "proof", evidence, {"signer": witness.public_key}, "$7,299.13"
        altered = deepcopy(evidence)
        altered["events"][1]["event"]["detail"] += "!"
        yield "proof", altered, {"signer": witness.public_key}, None

    race = BudgetDemo(root)
    pool = race.run()["pool"]
    race.recover(pool)
    auditor = audit.Auditor()
    closed = seal.seal(
        auditor.issue(race.revoke(pool)), auditor_key=auditor.public_key, provider=finance
    )
    assert seal.verify(
        closed, approval_key=DEMO_PIN, auditor_key=auditor.public_key, signer_key=finance.public_key
    )
    yield (
        "closeout",
        closed,
        {"signer": finance.public_key, "auditor": auditor.public_key},
        "$4,000",
    )

    # A correctly countersigned discrepancy still fails independent reconciliation.
    second_auditor = TestSigner()
    record = deepcopy(closed["audit"])
    del record["signature"]
    record["public_key"] = second_auditor.public_key
    record["exchange"]["receipts"][0]["cents"] += 1
    record["signature"] = second_auditor.sign(canonical(record))
    bad = {"kind": seal.KIND, "audit": record}
    bad |= {"signature": finance.sign(canonical(bad)), "public_key": finance.public_key}
    yield (
        "closeout",
        bad,
        {"signer": finance.public_key, "auditor": second_auditor.public_key},
        None,
    )


def cases(root: Path):
    for kind, data, keys, expected in exports(root):
        raw = canonical(data).decode()
        pins = {"approval": DEMO_PIN, **keys}
        if expected is None:
            yield kind, "inconsistent", raw, pins, None
            continue
        yield kind, "valid", raw, pins, expected
        for key in pins:
            yield kind, f"wrong {key}", raw, pins | {key: "00" * 32}, None
        yield kind, "same key", raw, pins | {"signer": DEMO_PIN}, None
        yield kind, "duplicate key", '{"\\u0073ignature":"extra",' + raw[1:], pins, None
        yield kind, "decimal", raw.replace(":500000,", ":500000.0,", 1), pins, None
        yield kind, "truncated", raw[:-1], pins, None


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        subprocess.run(
            [
                "node",
                "node_modules/typescript/bin/tsc",
                "--module",
                "commonjs",
                "--target",
                "ES2022",
                "--strict",
                "--skipLibCheck",
                "--outDir",
                str(root),
                "lib/receipts.ts",
            ],
            cwd=SITE,
            check=True,
            timeout=60,
        )

        def verify(case):
            kind, label, raw, pins, expected = case
            checked = subprocess.run(
                ["node", "-e", RUN, str(root / "receipts.js")],
                input=json.dumps({"kind": kind, "raw": raw, "pins": pins}),
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            result = json.loads(checked.stdout)
            if expected is None:
                assert result is None, (kind, label)
            else:
                assert result and expected in dict(result["facts"]).values(), (kind, label)

        with ThreadPoolExecutor(max_workers=os.process_cpu_count()) as workers:
            results = list(workers.map(verify, cases(root / "finance")))
        print(f"PASS {len(results)} receipt checks · activation, publisher history and finance")


if __name__ == "__main__":
    main()
