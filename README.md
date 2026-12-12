# SantaShield by Aubric

**The team signed off on $5,000. The publisher saved $50,000. The signature still checks out.**

A reviewer approved the original ad. A media buyer is about to launch a different one. SantaShield compares the saved campaign with the signed approval and pauses the simulator if a single field changed. On desktop, Grok drafts edits and a buyer uses a key from 1Password to authorize the exact matching revision.

**[Try SantaShield ↗](https://santashield.vercel.app/)** · [Walk through the campaign](#catch-the-extra-zero) · [Explore the architecture](docs/architecture.md) · [Verify an export](#check-a-real-export) · [Inspect CI](.github/workflows/verify.yml)

[![SantaShield gives a paid media team two ways to start, reviewing a flagged campaign or verifying final export files](docs/landing.jpg)](https://santashield.vercel.app/)

## Catch the extra zero

Evergreen Toys wants to advertise a little red truck for the holidays. The creative earned a sample **Ship** verdict from [Aubric](https://aubric.ai). The media buyer approved the image, copy and seven launch settings. Choose **Review flagged ad** on the home page.

![The Evergreen Toys launch review shows the signed $5,000 budget, a saved $50,000 budget and a paused campaign](docs/preview.jpg)

1. **Restore the approved ad.** Compare the budgets, restore $5,000 and activate the simulator. Restoring the ad alone leaves it inactive.
2. **Change the promise.** Choose **Open publisher**. In the second tab, select **New promise → Save to simulator**. Watch the first tab pause the campaign over a new Christmas delivery guarantee even though the budget still matches.
3. **Test the evidence.** Choose **Verify proof → Change one digit**. See which check fails, restore the digit and download the original history. A valid proof can document a paused launch.

The ad, evaluation and exchange are fictional. The $45,000 gap illustrates a difference in approved spend. No money changes hands.

## Why a media team would use it

A creative review can finish days before launch. The media buyer still needs to check the export, account, URL and spend. SantaShield gives the reviewer, buyer and finance team a common record they can each verify.

| Who | Decision | Evidence |
| --- | --- | --- |
| Reviewer | Which version did we approve? | A [signed manifest](docs/aubric.md) binds the evaluation to the exact creative, copy and settings. |
| Media buyer | Did anything change before launch? | A local file check covers all nine fields. A signed history records publisher edits in order. |
| Finance | Did a retry create another charge? | An [audit](preview/audit.py) compares individual orders and receipts. A [separate signer](preview/seal.py) can countersign a reconciled closeout. |

The [proposed agency pilot](preview/PLAYBOOK.md#proposed-30-day-agency-pilot) measures added review time, unnecessary holds and mismatches missed by the existing process. The [batch checker](docs/portfolio.md) applies the same comparison to multiple exports in a release pipeline.

## Run the full demo

Use [uv](https://docs.astral.sh/uv/), Node.js 22.14 or newer and npm. The launcher sets up Python 3.14, builds Next.js 16 with React 19 and starts the private FastAPI service. The first build may need internet access.

| Mode | How to start | What runs |
| --- | --- | --- |
| Hosted reviewer | Open [santashield.vercel.app](https://santashield.vercel.app/) and choose **Review flagged ad** | Isolated two-tab simulation, browser file checks and signed proof. Shared budget replays a recorded race. |
| Desktop with live providers | `./preview/run` | Grok drafts, 1Password signing and a new four-process budget race. |
| Desktop rehearsal | `./preview/run offline` | The same publisher and worker processes with no provider credentials. No finance countersignature. |

For either desktop mode, run the command from the project root and open [127.0.0.1:8130](http://127.0.0.1:8130) in Chrome. The [demo playbook](preview/PLAYBOOK.md) walks through a one-minute review. The deployed example has no access to the desktop vault or xAI credits. An authorized hosted operator can use the [receipt inspector](site/app/operator/Inspector.tsx) to verify a saved activation, publisher proof or finance closeout on their device.

### Live Grok and 1Password setup

Set `XAI_API_KEY` in the environment or the ignored root `.env`. [Connect the 1Password CLI](https://www.1password.dev/cli/app-integration/) and create two distinct, randomly generated signing secrets. Each should have at least 32 bytes of randomness. Override either reference in the launch environment if needed.

| Purpose | Reference variable | Default field |
| --- | --- | --- |
| Authorize a matching publisher revision | `SANTASHIELD_OP_REF` | `op://SantaShield/Orders/password` |
| Countersign a reconciled audit | `SANTASHIELD_CLOSEOUT_REF` | `op://SantaShield/Closeout/password` |

Use **Draft with Grok** or open the publisher to propose a change. Sending a request shares the fictional note, sample copy and budget with xAI and uses API credits. You decide whether to save it. Grok has no publishing or signing tools.

After restoring a match, choose **Authorize with 1Password**. The desktop service reads the configured secret, signs the exact revision and rechecks it before activation. A change during unlock invalidates the request. A failed unlock stops signing.

In a live desktop run, the operator authorized the $5,000 revision using a 1Password field. A one-cent edit immediately paused the simulator and removed the active authorization. After a separate budget race, the finance closeout verified under a different key.

### Crash a buyer after delivery

Open **Shared budget → Start race** on desktop or **Replay race** in the hosted example. Four processes request $2,000 each against the same $5,000 approval. Two orders fit. One worker exits after the exchange records delivery and before the ledger receives its reply.

| Stage | Committed | Reserved | Exchange receipts |
| --- | ---: | ---: | ---: |
| Missing reply | $2,000 | $2,000 | 2 totaling $4,000 |
| **Retry safely** | $4,000 | $0 | 2 totaling $4,000 |
| **Revoke approval** | $4,000 | $0 | New $1 request denied |

Recovery retrieves the existing receipt. In live mode, **Seal with 1Password** signs the resulting audit with the finance key. [Follow the transaction and verify all three signatures](docs/architecture.md#signatures-and-keys).

## Check a real export

Choose **Check my files** on the home page. Supply the signed manifest, final image, exact UTF-8 copy and [seven settings](examples/campaign/launch.json) from the buyer’s export. Files stay in the browser. For a first run, download the sample ZIP, unzip it and use the sample key.

For real work, obtain the reviewer’s public key through a separate trusted channel. Set `TRUSTED_PUBLIC_KEY` to its 64-character hex value. The same check runs from the command line.

```bash
uv run --python 3.14 --frozen python -m scripts.verify_launch manifest.json \
  --public-key "$TRUSTED_PUBLIC_KEY" \
  --creative final/creative.png --copy final/copy.txt --settings final/launch.json
```

Exit code 0 covers those exact files and settings. Recheck after any edit or re-export. [Connect an existing Aubric evaluation](docs/aubric.md#optional-read-only-aubric-lookup) to the separate reviewer workflow. The sample campaign uses a bundled evaluation.

<details>
<summary>Verify the bundled campaign from a fresh checkout</summary>

This command pins the example reviewer's public key. It needs uv and no provider account.

```bash
uv run --python 3.14 --frozen python -m scripts.verify_launch preview/manifest.json \
  --public-key e4436109fee15ff71771ff80c54fc5d6986dbed3b5fc8346800759d9860ca3cf \
  --creative examples/campaign/creative.png \
  --copy examples/campaign/copy.txt \
  --settings examples/campaign/launch.json
```

Expect `PASS · Creative, copy and launch settings match the pinned clearance.`

</details>

## What the drills showed

| Reproducible local drill | Observed result |
| --- | --- |
| [Publisher edits and competing activations](scripts/preview_drill.py) | 512 checks passed across 32 simulated campaigns. Every pair of activation requests for one ready revision had one winner. |
| [Duplicate bids and worker recovery](scripts/budget_drill.py) | 18 processes submitted 256 distinct $39 bids twice each. The exchange recorded 128 placements totaling $4,992. Recovery closed a $39 gap with no additional placement. |
| [Final export comparison](scripts/campaign_drill.py) | Both unchanged exports passed, including a renamed image. All eight single-field changes were blocked. |

These synthetic runs measure local behavior. [Reproduce the evidence](docs/architecture.md#reproduce-the-evidence) or inspect the [hosted review limits](docs/architecture.md#hosted-review-on-vercel).

Built for [Santa’s Agenthon](https://luma.com/1password-hra2). The [original workshop demo](docs/pitch.md) applies the same idea to a toy order. Run `./demo` with Grok and 1Password, or `./demo local local` for the [offline workshop](http://127.0.0.1:8125) and [campaign signer](http://127.0.0.1:8125/campaign).

[DM Sans](santashield/static/dm-sans-LICENSE.txt) · [Fraunces](santashield/static/fraunces-LICENSE.txt) · [Lucide](santashield/static/lucide-LICENSE.txt)
