# SantaShield by Aubric

**Three campaigns pass review. Only two fit the client’s $5,000 limit.**

In this example, Juniper Travel approves $2,000 each for Lisbon, Kyoto and Sedona across three ad accounts. Two buyers reserve $4,000 for Lisbon and Kyoto. When the platform fails to confirm Lisbon’s launch, can the next buyer use that money for Sedona?

SantaShield keeps Lisbon’s $2,000 unavailable until the buyer checks the platform and records the outcome. It tracks approvals, compares campaign exports and gives finance a signed history of reservations and handoffs.

**[Try the three-account example ↗](https://santashield.vercel.app/scenario)** · [Open a workspace](https://santashield.vercel.app/workspace) · [Verify a signed audit](https://santashield.vercel.app/verify) · [Architecture](#architecture) · [Pilot guide](docs/pilot.md)

**[Try it with Grok Bot ↗](https://santashield.vercel.app/grok)** · [Check a personal order](https://santashield.vercel.app/login#personal-agent) · [Why the recipient matters](#why-personal-agents-need-to-verify-actions)

[![The shared limit shows how much is available for campaign releases and which handoffs still need a decision.](docs/releases.jpg)](https://santashield.vercel.app/scenario)

*Fictional campaign data. Buyers launch ads and check delivery in the ad platform.*

## Give Grok Bot a way to check its work

Santa approved 100 toys for $500. The invoice still says $500. One digit in the payee account changed. Can the Bot spot it before anyone pays?

1. Open the [Grok Bot walkthrough](https://santashield.vercel.app/grok) and choose **Run the check**. The browser calls the live SantaShield tool. Check the returned accounts, then choose **Check the original**.
2. In Grok Bot desktop, add `https://santashield.vercel.app/mcp` as a **Remote HTTPS** connector named **SantaShield**. Leave authentication empty.
3. Select **Open in Grok Bot** on the walkthrough, review the draft and send it. Look for two tool calls in Grok Bot’s logs. The changed invoice should return `BLOCKED` and the approved version should return `MATCH`.

Switch to **Ad budget** to repeat the check with a campaign that went from $5,000 to $50,000. The [two tools](site/lib/grok-tools.ts) use fictional examples and share the comparison code with the website. They cannot place orders, launch ads or access private records. The [connection guide](docs/grok-bot.md) covers the prompts, the tool responses and the separate desktop signing step with 1Password.

**Verified on the public endpoint.** Grok 4.7 called `check_gift_order` through the xAI Responses API. The returned tool record showed `BLOCKED` for the change from `NP-1225` to `NP-1226`, with no payment sent. [Reproduce the call](docs/grok-bot.md#reproduce-the-grok-api-check). The native Grok Bot app requires a separate sign-in and connector setup.

<details>
<summary>See the changed payee and the Grok Bot connection settings</summary>

[![The synthetic order was blocked because the payment account changed by one digit. Grok Bot connector settings and the sample request appear beside the result.](docs/grok-bot.jpg)](https://santashield.vercel.app/grok)

</details>

## Why personal agents need to verify actions

**“Buy one $48 birthday gift for my niece and send it to her home.”** The agent signs in to the right store. The cart still says $48. At checkout, the store has filled in your old address. A spending limit would let the order through.

When you shop yourself, you get one last look at the address before you click **Place order**. When you delegate, the agent may be the only one looking at that screen. [1Password describes how a person can approve a sign-in](https://1password.com/personal-ai-agent-integrations). The agent still needs to check what it is about to do with that access.

| What changed | What the agent should do |
| --- | --- |
| An email says to ship elsewhere | Keep the destination you approved. Show the difference and ask you before changing it. |
| The checkout now says “$48 monthly” | Stop. A recurring charge needs a new decision, even if today’s total matches. |
| The store stops responding after submission | Keep the $48 reserved while the outcome is unknown. Look up the original order before trying again. |
| The store returns a receipt | Match the merchant, item, quantity, total and destination to your approval. Flag missing or conflicting details. |

**The agent that acts should verify the request itself.** If a shopping agent tells a payment agent “the user approved $48,” the payment agent still needs the original terms. Otherwise a one-time purchase and a monthly subscription look identical.

The same check matters when no money moves. An agent asked to share one tax form with your accountant should check the actual file, recipient and access level before it sends anything.

**[Try the checkout in your browser](https://santashield.vercel.app/login#personal-agent).** Choose a different payee, a monthly charge or an extra zero. Check the order, then restore the approved terms. In the [workshop](docs/pitch.md#if-the-judges-want-a-turn), the [policy](santashield/policy.py) blocks signing even if the analyst says the changed order is safe. In the [Aubric campaign demo](docs/aubric.md), a genuine approval can still verify while the saved ad has a different budget.

These are simulations. SantaShield does not place personal orders or send documents. [See how an agent can check authorization, handle a timeout and verify the result](docs/architecture.md#verification-for-personal-agents).

## Architecture

The client reviews a single campaign. The buyer uploads a fresh CSV. The server checks the latest match and remaining capacity before recording a reservation. Finance can verify the signed ledger in a browser or independently with Python.

[![The Next.js workspace checks client approvals and campaign CSV rows, persists the encrypted release history and signs an audit that Python can verify offline.](docs/architecture.svg)](docs/architecture.svg)

[Open the full diagram](docs/architecture.svg) · [Follow an approval](docs/architecture.md#campaign-budget-workspaces) · [See how allocation works](docs/architecture.md#shared-limit-and-allocation) · [Trace desktop signing](docs/architecture.md#desktop-launch-and-settlement)

## From a media plan to a launch decision

1. **Request approval.** The buyer pairs the draft’s account and campaign IDs with the budget from the client’s media plan. The client opens a one-use link and approves or declines.
2. **Compare a fresh CSV.** A match requires both IDs, a current approval and exact agreement on currency, period and amount. Missing approved campaigns get flagged too.
3. **Set a shared limit.** For one client and currency, the planner finds how many eligible lifetime campaigns fit. The buyer chooses which to reserve. Unused holds expire after ten minutes.
4. **Record the handoff.** Begin the handoff before acting in the ad platform. An unresolved or confirmed launch counts against the limit. If the buyer records that the campaign never launched, the amount becomes available again.

Follow the [Juniper walkthrough](https://santashield.vercel.app/scenario) and watch the available budget at each step.

| Team action | On hold | Awaiting result | Available |
| --- | ---: | ---: | ---: |
| Reserve Lisbon and Kyoto | $4,000 | $0 | $1,000 |
| Begin Lisbon’s launch, receive no reply | $2,000 | $2,000 | $1,000 |
| Sedona’s $2,000 reservation is declined | $2,000 | $2,000 | $1,000 |
| Retry the original Lisbon request | $2,000 | $2,000 | $1,000 |
| Confirm Lisbon never launched | $2,000 | $0 | $3,000 |
| Reserve Sedona | $4,000 | $0 | $1,000 |

Try the [sample CSV](docs/pilot.md) or the [read-only Meta exporter](docs/pilot.md#optional-read-only-meta-export). The workspace sends the full CSV to the server and stores encrypted comparisons and decisions. It cannot see later platform edits, measure spend or pause a live ad.

## Verify a release

Open the [browser verifier](https://santashield.vercel.app/verify) and choose **Try a fictional example → Change one cent**. Juniper’s audit verifies under a disposable example key. The edited balance fails verification.

1. The buyer chooses **Shared limit → Signed audit** and shares the JSON with finance. Keep the workspace access code private.
2. Finance opens **Signing key**, confirms the key with the operator separately and selects the signed file. Add an earlier verified audit from the same workspace to check continuity.
3. Choose **Verify audit** to check the signature, replay the history and recompute balances. Finance can match an original CSV byte for byte against the signed SHA-256 digests and select **Print summary**. **Selected files stay on the device.**

The result covers the server’s records. Check actual launch outcomes with the ad platform. Use a verifier deployment your team trusts or run the [independent Python verifier](docs/architecture.md#verify-a-release) offline. Ordinary comparison reports are unsigned.

<details>
<summary>Verify an audit from the command line</summary>

Save the download as `release.json` in Downloads. Set `PINNED_KEY` to the independently confirmed [issuer public key](https://santashield.vercel.app/workspace/public-key) in lowercase hex. Run this from the repository root with [uv](https://docs.astral.sh/uv/).

```bash
uv run --python 3.14 --frozen --no-env-file python -m scripts.verify_release \
  "$HOME/Downloads/release.json" --public-key "$PINNED_KEY"
```

Add `--previous "$HOME/Downloads/prior.json"` to check that an earlier verified history is intact.

</details>

<details>
<summary>See the buyer’s campaign approval queue</summary>

![The buyer’s workspace shows five fictional approval requests. One of three exported campaigns needs review.](docs/workspace.jpg)

</details>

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

- **Hosted workflow in local tests.** Six approved campaigns competed for two slots. [Two reservations succeeded](site/tests/register-api.test.mjs) and four were declined. Eight simultaneous copies of one request created one reservation. The [allocator](site/tests/allocate.test.mjs) matched exhaustive search on 2,048 small cases.
- **Live providers on desktop.** Grok drafted an edit. The operator used a key from 1Password to authorize the matching $5,000 revision. A one-cent edit paused the simulator. A separate finance signature verified after recovery.
- **Synthetic drills.** The publisher passed 512 checks across 32 campaigns. An 18-process exercise recovered a missing receipt and finished with 128 simulated placements totaling $4,992. Two unchanged exports passed and eight altered exports failed. [Reproduce the results](docs/architecture.md#reproduce-the-evidence) or [inspect CI](.github/workflows/verify.yml).
- **Still to validate.** The Meta adapter uses mocked responses in tests. A live account comparison and an agency pilot are needed to measure coverage and business impact. All example budgets are fictional.

Built for [Santa’s Agenthon](https://luma.com/1password-hra2). The [original workshop](docs/pitch.md) runs with `./demo` or `./demo local local` for the [offline exercise](http://127.0.0.1:8125).

[DM Sans](santashield/static/dm-sans-LICENSE.txt) · [Fraunces](santashield/static/fraunces-LICENSE.txt) · [Lucide](santashield/static/lucide-LICENSE.txt)
