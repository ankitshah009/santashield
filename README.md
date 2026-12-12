# SantaShield by Aubric

**Your client approved $5,000. The campaign export says $50,000.**

SantaShield flags that extra zero before launch. Paid media teams collect client decisions, compare campaign exports and share a report showing what changed.

**[Open a workspace ↗](https://santashield.vercel.app/workspace)** · [Try the fictional campaign](https://santashield.vercel.app/) · [Architecture diagram](#architecture) · [Run a two-week pilot](docs/pilot.md)

[![The buyer’s workspace shows five approval requests. One of three exported campaigns needs review.](docs/workspace.jpg)](https://santashield.vercel.app/workspace)

*Example workspace with fictional clients. The buyer can open the latest report or look up an earlier decision by campaign ID.*

## Architecture

The client reviews the media plan through a one-use link. The buyer then uploads a fresh export of the ad settings. SantaShield compares each campaign with its approval and flags differences before launch.

[![The Next.js workspace compares a client decision with campaign CSV rows, saves encrypted history in private Vercel Blob and returns a report. The separate desktop simulator checks signed creative revisions.](docs/architecture.svg)](docs/architecture.svg)

[Open the full diagram](docs/architecture.svg) · [Follow a request through the API](docs/architecture.md#campaign-budget-workspaces) · [Trace desktop signing and settlement](docs/architecture.md#desktop-launch-and-settlement)

## From a media plan to a launch decision

1. **Request approval.** The buyer pairs the draft’s account and campaign IDs with the budget from the client’s media plan. The client opens a one-use link and approves or declines.
2. **Compare a fresh CSV.** A match requires both IDs, a current approval and exact agreement on currency, period and amount. Missing approved campaigns get flagged too.
3. **Resolve exceptions.** The account lead reviews the CSV or JSON report. The buyer corrects the platform settings and checks a new export before launch.

For a **USD 5,000 lifetime** approval, three exports produce three different decisions.

| Export | Finding | Next action |
| --- | --- | --- |
| USD 50,000 lifetime | Above budget by USD 45,000 | Correct the extra zero or request a revised approval. |
| USD 5,000 daily | Budget period changed | Confirm the intended period with the client. |
| USD 5,000 lifetime | Matched | Continue the usual creative and delivery checks. |

Try the [sample CSV](docs/pilot.md) or use the [read-only Meta exporter](docs/pilot.md#optional-read-only-meta-export). A check covers the submitted snapshot. SantaShield cannot see later platform edits, measure spend or pause a live ad.

The workspace sends the CSV to the server and stores encrypted comparisons and decision details. Reports are unsigned. Link holders supply their own names, so confirm their authority separately. [See retention and access limits](docs/architecture.md#campaign-budget-workspaces).

## Where Aubric fits

Once [Aubric](https://aubric.ai) evaluates a creative, a reviewer can [bind that decision to an exact ad](docs/aubric.md) by signing the image and copy hashes plus seven launch settings.

Obtain the reviewer’s public key separately. Choose **Check my files with a signed Aubric approval** on the home page or use the [batch checker](docs/portfolio.md). This signed creative check runs independently of the budget workspace and keeps files on the device.

<details>
<summary>Verify the bundled campaign with one command</summary>

From a checkout with [uv](https://docs.astral.sh/uv/), verify the fictional reviewer’s signature.

```bash
uv run --python 3.14 --frozen python -m scripts.verify_launch preview/manifest.json \
  --public-key e4436109fee15ff71771ff80c54fc5d6986dbed3b5fc8346800759d9860ca3cf \
  --creative examples/campaign/creative.png \
  --copy examples/campaign/copy.txt \
  --settings examples/campaign/launch.json
```

Expect `PASS · Creative, copy and launch settings match the pinned clearance.`

</details>

## Try the publisher simulator

Choose **Try the demo** on the [home page](https://santashield.vercel.app/) to review the flagged Evergreen Toys ad. Restore $5,000, activate the simulator and open the publisher in a second tab. Save a new delivery promise. The first tab pauses the fictional campaign. Choose **Verify proof** and change one digit to see the verifier reject the altered history.

<details>
<summary>See the campaign and the paused launch</summary>

![The fictional Evergreen Toys campaign on the SantaShield home page](docs/landing.jpg)

![The publisher simulator shows the approved $5,000 budget and the saved $50,000 budget](docs/preview.jpg)

</details>

**Shared budget** replays a recorded race between four buyers. Desktop mode runs the workers again. A worker exits after delivery, and a retry recovers the receipt without another placement. [Verify the signatures](docs/architecture.md#signatures-and-keys).

<details>
<summary>Run the desktop demo with Grok and 1Password</summary>

Install [uv](https://docs.astral.sh/uv/), Node.js 22.14 or newer and npm. From the repository root, run `./preview/run` for live providers or `./preview/run offline` to rehearse without credentials. The launcher builds the Next.js site and starts a private Python 3.14 service. Open [127.0.0.1:8130](http://127.0.0.1:8130) and follow the [demo playbook](preview/PLAYBOOK.md). [Workspace hosting](docs/architecture.md#prepare-a-deployment) is separate.

For live drafting, supply `XAI_API_KEY` in the environment or ignored root `.env`. Grok receives the fictional note, sample copy and budget when asked to draft. A person decides whether to save it. The request uses xAI credits.

For signing, [connect the 1Password CLI](https://www.1password.dev/cli/app-integration/) and use two distinct secrets with at least 32 random bytes each. The local service reads the selected field and signs on the operator’s machine.

| Purpose | Default 1Password reference | Override |
| --- | --- | --- |
| Authorize the matching revision | `op://SantaShield/Orders/password` | `SANTASHIELD_OP_REF` |
| Sign a reconciled closeout | `op://SantaShield/Closeout/password` | `SANTASHIELD_CLOSEOUT_REF` |

</details>

## What has been verified

- **Live providers on desktop.** Grok drafted an edit. The operator used a key from 1Password to authorize the matching $5,000 revision. A one-cent edit paused the simulator. A separate finance signature verified after recovery.
- **Synthetic drills.** The publisher passed 512 checks across 32 campaigns. An 18-process exercise recovered a missing receipt and finished with 128 simulated placements totaling $4,992. Two unchanged exports passed and eight altered exports failed. [Reproduce the results](docs/architecture.md#reproduce-the-evidence) or [inspect CI](.github/workflows/verify.yml).
- **Still to validate.** The Meta adapter uses mocked responses in tests. A live account comparison and an agency pilot are needed to measure coverage and business impact. The $45,000 difference above is fictional.

Built for [Santa’s Agenthon](https://luma.com/1password-hra2). The [original workshop](docs/pitch.md) runs with `./demo` or `./demo local local` for the [offline exercise](http://127.0.0.1:8125).

[DM Sans](santashield/static/dm-sans-LICENSE.txt) · [Fraunces](santashield/static/fraunces-LICENSE.txt) · [Lucide](santashield/static/lucide-LICENSE.txt)
