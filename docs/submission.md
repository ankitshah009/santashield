# SantaShield by Aubric

**Santa approved $5,000. The publisher saved $50,000. The signature still verifies. Would you launch it?**

SantaShield checks the action about to happen against the version a person approved. In Santa’s workshop, Grok flags a suspicious payment request. The agent catches the changed account, retrieves the trusted order and signs a release for a hundred toys.

The same problem follows those toys into a holiday ad. A sample Aubric review says Ship. A media buyer approves the exact image, copy and seven launch settings. SantaShield reads the saved ad back from a simulated publisher and catches a $45,000 discrepancy. Change the promise in a second tab and watch the first tab pause the campaign.

On desktop, Grok can draft a change. A person chooses whether to save it. Only an exact match is eligible for activation. The service reads a dedicated 1Password field to sign that revision, then checks again before activating. In a live run, changing the budget by a single cent invalidated the activation.

## The part to try live

Open [the Grok Bot walkthrough](https://santashield.vercel.app/grok). Santa still sees $500 for 100 toys. Click **Run the check** to reveal the one-digit change from `NP-1225` to `NP-1226`. Click **Check the original**. The browser calls the live, read-only SantaShield tools with fictional data. For the same check in Grok Bot, [connect SantaShield](grok-bot.md), choose **Open in Grok Bot** and send the draft. Switch to **Ad budget** for the $45,000 discrepancy.

Open [SantaShield](https://santashield.vercel.app/) and choose **Try the demo** to compare the approved campaign with the publisher’s version. Choose **Check my files** to verify a signed creative export on your device.

Choose **Shared budget → Start race** on desktop or **Replay race** for the signed recording on the hosted site. Four buying processes each request $2,000 against one signed $5,000 approval. Two get through. One worker exits after delivery, before the controller gets its receipt. The controller keeps the amount reserved. **Retry safely** retrieves the original receipt. **Revoke approval** blocks even $1 of the $1,000 left over.

Two SQLite stores independently enforce the budget. Short-lived Ed25519 tickets bind each placement to the approval and buyer. A replacement worker gets a fresh lease. The exchange deduplicates on the original request ID. In the desktop run, a second 1Password field supplied a distinct finance key. The signed closeout verified offline.

In a separate local drill, 256 bids were each submitted twice. The exchange recorded 128 placements totaling $4,992 under the $5,000 cap. Crash recovery closed the $39 difference with zero duplicate placements. Run `uv run --python 3.14 python -m scripts.budget_drill` to reproduce it.

## After the holidays

[Personal agents face the same decision](https://santashield.vercel.app/login#personal-agent). You ask an agent to buy one $48 gift. At checkout, the price still says $48 but the order now repeats monthly. A secure sign-in and a spending cap can both succeed while the agent commits you to a subscription. [The agent needs to verify the final terms and the result](architecture.md#verification-for-personal-agents). If the store never sends a confirmation, it must check the first order before trying again.

Choose **Open workspace** to record a client’s budget decision and compare a fresh campaign CSV. The [agency pilot](pilot.md) explains what goes to the server and how to measure review time, false alarms and missed changes. The separate signed creative check can also run on a [batch of campaigns](portfolio.md) in a release pipeline.

The workshop uses a temporary signing key. In the campaign recording, the desktop service reads a dedicated field from 1Password to sign the restored $5,000 revision. Grok drafts a $7,299 budget and a Christmas delivery promise. The hosted reviewer has no access to those credentials. The campaign uses a fictional Aubric evaluation and a simulated publisher. No ads ran or goods shipped.
