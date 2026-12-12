# SantaShield by Aubric

**Santa approved $5,000. The publisher saved $50,000. The signature still verifies. Would you launch it?**

SantaShield checks the action about to happen against the version a person approved. In Santa’s workshop, Grok flags a suspicious payment request. The agent catches the changed account, retrieves the trusted order and signs a release for a hundred toys.

The same problem follows those toys into a holiday ad. A sample Aubric review says Ship. A media buyer approves the exact image, copy, account, market, destination and spend. SantaShield reads the saved ad back from a simulated publisher and stops a $45,000 discrepancy. A judge can edit the campaign from another tab. Grok can suggest changes. Only an exact match can be activated.

## The part to try live

Choose **Shared budget → Start race**. Four buying processes each request $2,000 against one signed $5,000 approval. Two get through. One worker exits after delivery, before the controller gets its receipt. The controller keeps the amount reserved. **Retry safely** retrieves the original receipt. **Revoke approval** blocks even $1 of the $1,000 left over.

Two SQLite stores independently enforce the budget. Short-lived Ed25519 tickets bind each placement to the approval and buyer. A replacement worker gets a fresh lease. The exchange deduplicates on the original request ID. Finance can verify a signed reconciliation offline.

In a separate local drill, 256 bids were each submitted twice. The exchange recorded 128 placements totaling $4,992 under the $5,000 cap. Crash recovery closed the $39 difference with zero duplicate placements. Run `uv run --python 3.14 python -m scripts.budget_drill` to reproduce it.

## After the holidays

An agency can check an actual export in its browser or check a [batch of campaigns](portfolio.md) in a release pipeline. The proposed [Aubric pilot](../preview/PLAYBOOK.md) measures review time, false alarms and changes the existing handoff missed.

The recording uses live xAI calls and local signing keys. Optional 1Password CLI signing requires a dedicated signing secret. The demo uses a sample Aubric evaluation. No connected ad account, live 1Password vault or live Aubric verdict was used. Money, goods, placements and savings are simulated.
