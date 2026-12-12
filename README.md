# SantaShield by Aubric

**Evergreen Toys approved a $5,000 holiday ad. The publisher saved $50,000. The original signature still verifies.**

SantaShield reads the saved ad back from a simulated publisher and pauses the launch if it differs from the signed approval.

[Demo playbook and buyer pilot](preview/PLAYBOOK.md) · [Campaign approval guide](docs/aubric.md) · [Batch checks](docs/portfolio.md) · [Workshop pitch](docs/pitch.md)

![SantaShield catches a tenfold increase in the approved holiday budget](docs/preview.jpg)

## Run the publisher demo

Install [uv](https://docs.astral.sh/uv/). From the project root, run `./preview/run` and open [SantaShield](http://127.0.0.1:8130) in a recent Chrome browser. The launcher uses Python 3.14 and the frozen lockfile. After setup, the default demo runs offline.

1. **Review the launch** shows the extra zero. Choose **Restore approved ad**, then **Activate in simulator**. Restoration alone leaves the ad inactive.
2. Choose **Open publisher**. In the second tab, change the budget or copy and save. The first tab shows the pause. Try **Verify proof → Change one digit** to see the browser reject altered history.
3. **Shared budget → Start race** runs four processes requesting $2,000 each. Two fit. One worker crashes after the exchange records delivery. **Retry safely** recovers its receipt. The exchange still shows two receipts totaling $4,000. **Revoke approval** tests a $1 request against the remaining $1,000.

For optional live drafting, restart with `./preview/run xai` and supply `XAI_API_KEY` through the environment or the ignored project `.env`. **Try a publisher edit → Draft an edit with Grok → Send to Grok & draft** sends the fictional instruction, sample copy and budget to xAI and consumes credits. A person chooses whether to save the draft.

## Check a real export

Choose **Check my files**. To practice, download and unzip the [sample](http://127.0.0.1:8130/example.zip), choose **Use sample key**, select the four files and click **Verify on device**. Add one character to `copy.txt` and check again.

For an agency handoff, get the reviewer’s Ed25519 public key through an independent channel. Pair the signed `manifest.json` with the buyer’s actual creative, UTF-8 copy and [seven launch settings](examples/campaign/launch.json). The browser checks the selected files locally. A match covers those bytes and settings at review time. It cannot detect a later platform edit.

For an agency handling multiple launches, the [portfolio command](docs/portfolio.md) checks a directory of exports, flags repeated clearances or evaluation IDs and emits a redacted JSON report for CI. The optional shared SQLite registry claims every approval in a batch together or none at all. Only a new `claimed` result permits a new handoff. A `replayed` result means the same batch was already claimed.

## How the checks work

```mermaid
flowchart LR
    A[Signed approval] --> B[Compare nine saved fields]
    P[Simulated publisher] --> B
    B --> C[Pause or ask for activation]
    B --> D[Signed history]
    A --> E[Shared budget ledger]
    W[Four buying processes] --> E
    E -->|Signed tickets| F[Simulated exchange]
    F -->|Receipts| E
    E --> R[Reconcile each order]
    F --> R
    R -->|Revoked and balanced| S[Optional 1Password closeout]
```

The [publisher](preview/engine.py) reads SQLite state before activation and rejects stale revisions. A separate [witness](preview/proof.py) signs the snapshot and a hash of the ordered history. A valid proof can document a paused launch.

Each budget race has its own pool. The [ledger](preview/ledger.py) reserves integer cents in SQLite write transactions. A worker’s lease can expire while the reservation stays held. The [exchange](preview/exchange.py) checks the signed ticket and budget independently, then returns the original receipt on a matching retry.

**Export audit** captures the buyer ledger, exchange receipts and each difference under a separate audit signature. With `./preview/run xai 1password`, **Seal with 1Password** becomes available after revocation. Only a verified, balanced closeout can request the dedicated finance key. See the [setup and offline verification steps](preview/PLAYBOOK.md#finance-closeout).

## Create an approval or try the workshop

Run `./demo` for [Campaign check](http://127.0.0.1:8125/campaign). Try **New claim → Check against approval → Restore & recheck → Confirm & sign → Download manifest**. The [buyer guide](docs/aubric.md) covers reviewer-controlled files, offline verification and optional Aubric lookup.

The [Workshop inbox](http://127.0.0.1:8125) applies the same idea to a fictional $500 toy order. Verify the reroute, rescue the original and change a digit on the receipt. The workshop also supports `./demo grok-cli`, `./demo xai` and `./demo xai 1password`. The last mode derives a local signing key from a dedicated 1Password secret at `op://SantaShield/Orders/password` or `SANTASHIELD_OP_REF`. Live 1Password and Aubric access remain unverified.

## Reproduce the checks

```bash
uv sync --python 3.14 --frozen
uv run --python 3.14 pytest -n auto -q
uv run --python 3.14 ruff check preview santashield scripts tests
uv run --python 3.14 python -m scripts.preview_drill
uv run --python 3.14 python -m scripts.campaign_drill
uv run --python 3.14 python -m scripts.budget_drill
```

The drills write synthetic reports under `artifacts/`. For browser checks, use Chrome on macOS or install Chromium with `uv run --python 3.14 playwright install chromium`. Start `PORT=8131 ./preview/run`. In another terminal run `uv run --python 3.14 python -m scripts.check_preview` for two-tab enforcement and `uv run --python 3.14 python -m scripts.check_tools` for file checks, crash recovery and audit downloads.

**Scope.** Keep both servers on loopback. The demo trusts the local machine, clock and sample keys. Publisher sessions and the witness key reset on restart. The budget exercise uses separate on-disk records. The sample Aubric verdict is fictional. No ad network, real media spend, payment or shipment is involved.

Bundled licenses cover [DM Sans](santashield/static/dm-sans-LICENSE.txt), [Fraunces](santashield/static/fraunces-LICENSE.txt) and [Lucide](santashield/static/lucide-LICENSE.txt).
