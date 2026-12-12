# Who added the zero?

Run `./preview/run` from the project root and open [SantaShield](http://127.0.0.1:8130) in Chrome. The sample campaign is fictional. The $45,000 difference is exposure in a simulation.

## One minute with a judge

| Time | Show | Ask or explain |
| --- | --- | --- |
| 0–10s | **Review the launch** | “Evergreen signed off on $5,000. The publisher saved $50,000. Why is the signature still valid?” |
| 10–20s | **Compare all**, then **Restore approved ad → Activate in simulator** | “The signature covers the original. We reread what the publisher saved and compare the image, copy and seven settings.” |
| 20–35s | **Open publisher**. Let a judge change the copy and save in the second tab. | “Try adding a Christmas delivery promise. Watch the first tab pause the launch.” |
| 35–45s | **Verify proof → Change one digit → Restore digit** | “The approval and the history have separate signatures. A changed event breaks verification.” |
| 45–60s | Close the proof. Choose **Shared budget → Start race → Retry safely → Revoke approval**. | “Four processes want $8,000. Two orders fit. One worker crashes. Can we recover its receipt without placing another order?” |

For a longer demo, restart with `./preview/run xai` and a configured `XAI_API_KEY`. While active, choose **Try a publisher edit → Draft an edit with Grok**. Sending the sample request uses xAI credits. Review the proposed $7,299 budget and Christmas promise before saving. If drafting is unavailable, use **New promise** or type the edit directly.

## What the race should show

| Step | Ledger committed | Held | Exchange |
| --- | ---: | ---: | --- |
| Start race | $2,000 | $2,000 | Two receipts totaling $4,000 |
| Retry safely | $4,000 | $0 | The same two receipts |
| Revoke approval | $4,000 | $0 | The $1 probe fails and $1,000 remains locked |

The winning buyers can vary. An expired lease lets a replacement worker retry the same request. The original worker loses settlement authority. The simulated exchange checks the request ID and amount before returning its original receipt. Each new run creates an independent pool.

Choose **Export audit**. To compare the two local records after a run, take the `pool` ID from that file and replace `POOL_ID` below. Run the second command against the exported JSON to check the signed snapshot. Obtain trusted public keys from the operator separately. The local preview's `/config` exposes the current `audit_key` and `approval_key` for rehearsal.

```bash
uv run --python 3.14 python -m preview.reconcile POOL_ID --root .local/budget
uv run --python 3.14 python -m preview.audit SantaShield-revoked-audit.json \
  --public-key "$AUDIT_PUBLIC_KEY" --approval-key "$APPROVAL_PUBLIC_KEY"
```

The publisher’s **Download original** exports a separate record of ad revisions. Save it as `proof.json`. With independently trusted witness and approval public keys, check it offline.

```bash
uv run --python 3.14 python -m preview.proof proof.json \
  --public-key "$WITNESS_PUBLIC_KEY" --approval-key "$APPROVAL_PUBLIC_KEY"
```

A valid proof describes the recorded state at export. The local witness cannot establish that an external publisher reported every edit or that an older proof is still current.

## Finance closeout

1. [Sign in to the 1Password CLI](https://www.1password.dev/cli/app-integration/) on your machine. `op vault list` should succeed. Keep credentials outside the project, logs and chat.
2. Use a dedicated generated signing secret with at least 32 random bytes of entropy. The default [secret reference](https://www.1password.dev/cli/reference/commands/read/) is `op://SantaShield/Closeout/password`. Override `SANTASHIELD_OP_REF` with a reference, never a secret value. Keep the finance signer separate from the order signer.
3. Run `./preview/run local 1password` or `./preview/run xai 1password`. Start a new race and recover the receipt. Check that both sides show $4,000. Revoke the approval, review the exported audit and select **Seal with 1Password**.
4. The server rereads both stores, compares them with the exact signed audit and checks for zero outstanding reservations. Only then does the signer read its configured field using `op read`. It derives an Ed25519 key in local process memory. The vault does not sign remotely. A failed unlock produces no countersignature. Retry from the same dialog.
5. Share the finance, audit and approval public keys separately with the verifier. The server's audit key changes on restart. This command verifies the three signatures and recomputes reconciliation without accessing the vault.

```bash
uv run --python 3.14 python -m preview.seal SantaShield-closeout.json \
  --auditor-key "$AUDIT_PUBLIC_KEY" --signer-key "$FINANCE_PUBLIC_KEY" \
  --approval-key "$APPROVAL_PUBLIC_KEY"
```

The simulations trust the local operator, disk and clock. The issuer seed in `.local/budget` authorizes only simulated exchange tickets. Each new race intentionally starts a fresh pool. A real publisher would need to enforce one pool per approved campaign, reject unknown tickets and deduplicate at the point of delivery. The verifier authenticates a snapshot. It cannot tell where a key was kept.

## Proposed 30-day agency pilot

The buyer is a paid social lead accountable for client budgets and ad claims. Start with one account, platform and market. Keep the team’s normal launch review in place.

- **Days 1–5.** Pair each Aubric Ship decision with the media owner’s approved files and settings. Agree on a signer and confirm their key separately using the [campaign guide](../docs/aubric.md).
- **Days 6–25.** Use **Check my files** on 50 actual exports. Record review time and ask the buyer to adjudicate every mismatch. Separately seed ten budget edits and ten new claims in offline copies.
- **Days 26–30.** Propose a paid, read-only extension if all 20 seeded edits are caught, at most one false alarm occurs in the 50 exports, median added review time stays under a minute and the buyer confirms one issue their usual process missed. Otherwise investigate before expanding.
