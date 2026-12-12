# Who added a zero?

Evergreen Toys approved $5,000. The publisher saved $50,000. The signature is valid. **Would you launch?**

For a no-install walkthrough, open [santashield.vercel.app](https://santashield.vercel.app/) and choose **Try the demo**. Keep the publisher and review tabs in the same browser profile. **Shared budget → Replay race** steps through signed snapshots. Use the desktop version below for a fresh race, Grok drafts and 1Password signing.

Use uv, Python 3.14, Node.js 22.14 or newer and npm. From the project root choose one mode, then open [SantaShield](http://127.0.0.1:8130) in Chrome. Select **Try the demo** for the holiday launch scenario or **Check my files** for a signed creative export. First launch may download dependencies and build the site. Each simulator mode uses a fictional campaign, publisher and exchange. No ads run or money changes hands.

**Open workspace** goes to the [hosted budget workflow](../docs/pilot.md), even from the desktop home page. A workspace comparison uploads the CSV. The signed creative file check runs on your device.

| Command | Grok | Activation and finance |
| --- | --- | --- |
| `./preview/run offline` | Disabled | Rehearse activation without a vault. No finance seal. |
| `./preview/run xai local` | Live drafts | Rehearse with Grok and no vault. No finance seal. |
| `./preview/run` | Live drafts | 1Password required for activation and finance closeout. No automatic fallback. |

## One minute with a judge

| Time | Show | Ask or explain |
| --- | --- | --- |
| 0–10s | Point to the signed budget and publisher budget. | “The reviewer signed $5,000. What did the publisher actually save?” |
| 10–20s | Choose **Restore approved ad → Activate in simulator** in rehearsal. | “The signature covers the original. We reread the publisher’s image, copy and seven settings. All nine must match.” |
| 20–35s | Choose **Open publisher**. Let a judge select **New promise → Save to simulator** in the second tab. | “Did we approve guaranteed delivery by Christmas? Watch the first tab pause the launch.” |
| 35–45s | **Verify proof → Change one digit → Restore digit** | “The approval and the history have separate signatures. A changed event breaks verification.” |
| 45–60s | Close the proof. Choose **Shared budget → Start race → Retry safely → Revoke approval**. | “Four processes want $8,000. Two orders fit. One worker crashes. Can we recover its receipt without placing another order?” |

## Ask Grok for a change

Set `XAI_API_KEY` in the environment or the ignored project `.env` before starting either live drafting mode. Use **Draft an edit with Grok → Send to Grok & draft**. The request sends the fictional instruction, sample copy and original budget to xAI and uses credits. Keep customer data out of this step.

Review the proposed $7,299 budget and Christmas promise. Grok cannot authorize or save the edit. Choose **Save to simulator** and show both differences. If drafting is unavailable, use the **New promise** preset for a manual edit.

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

## Live activation and finance closeout

1. [Sign in to the 1Password CLI](https://www.1password.dev/cli/app-integration/) and prepare two distinct random signing secrets of at least 32 bytes each. Keep the values in the vault. Set only [secret references](https://www.1password.dev/cli/reference/commands/read/) in the launch environment.
2. The operator reference `SANTASHIELD_OP_REF` defaults to `op://SantaShield/Orders/password`. Finance uses `SANTASHIELD_CLOSEOUT_REF` and defaults to `op://SantaShield/Closeout/password`. Run `./preview/run`, restore the ad and choose **Authorize with 1Password**. A new edit while the vault is unlocking invalidates that authorization. After a successful activation choose **Receipt** to [verify the revision offline](../docs/architecture.md#signatures-and-keys).
3. Start a new race and recover the receipt. Check that both sides show $4,000. Revoke the approval, review the exported audit and select **Seal with 1Password**.
4. The server rereads both stores, compares them with the signed audit and checks for zero outstanding reservations. Only then does the finance signer read its configured field using `op read`. Both signers derive Ed25519 keys in local process memory. A failed unlock produces no countersignature.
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
