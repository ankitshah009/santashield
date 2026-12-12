# Run a campaign budget pilot

**Can a second person reproduce a launch decision and explain the remaining budget?** Test that with a buyer, client approver and account lead over two weeks. Keep the agency’s current launch review in place while a lead compares decisions. Start with the [three-account exercise](https://santashield.vercel.app/scenario) to see why three individually approved campaigns can still exceed the client’s limit.

The walkthrough below uses a fictional campaign. For client work, agree on who can see the records, where to store reports and when to remove them. A workspace sends the CSV to the server for comparison. Use only fields the team has permission to share.

## 1. Record the plan

1. The buyer [opens a workspace](https://santashield.vercel.app/workspace) and saves its reusable access code in a password manager. The app displays the code once. Anyone with it can manage the workspace. There is no email reset.
2. Choose one client, platform and budget commitment. Start with one account. If more accounts share this commitment, add their campaigns to the same workspace. Use the **client’s media plan** for the amount, currency and period. Copy both IDs from the draft campaign.
3. Choose **Request approval**. For practice, enter Evergreen Toys, Holiday collection, account `1234567890`, campaign `9876543210`, **USD 5,000 lifetime**. Pick a future UTC end date. Choose **Create approval link**.

The account and campaign IDs identify each row. A campaign rename alone passes, and a matching name under another account fails. Keep the client name consistent for shared limits. The IDs have no platform field. A commitment spanning platforms needs separate oversight because independent workspaces cannot enforce a combined limit.

## 2. Get a decision

Send the campaign link privately to the authorized approver. Keep the workspace code with the buyer. The approver opens the link on their own device, checks both IDs, amount, currency, period and end date against the plan, then records a name, an optional note and **Approve budget** or **Decline**.

- The link permits one decision. It expires after seven days or at the end of the selected UTC date, whichever comes first. Use **Replace link** on a pending request to invalidate the earlier one.
- The owner’s signed-in browser cannot decide its own request. Anyone else holding the link can decide under a self-entered name. Confirm the person’s authority through the team’s existing channel. Keep the original sign-off if independent identity evidence is required.
- If the plan changes, revoke its pending request or approval and request a fresh decision. Prior reports retain the original decision. A new check uses the current one.

## 3. Compare the saved budget

Export the complete set of in-scope campaigns as close to launch as possible. Keep a private copy with the export time. A report’s timestamp says when the file was checked. It cannot establish that the platform is still in that state.

Save this fictional example as UTF-8 CSV. The buyer accidentally added a zero after the approval.

```csv
Account ID,Campaign ID,Campaign name,Currency,Budget type,Budget
1234567890,9876543210,Holiday collection,USD,lifetime,50000.00
```

Choose **Compare CSV**, select the file and inspect the preview on your device. If the account or currency column is missing, you can supply a single value for the whole file. Choose **Compare budgets** to upload it.

Expect **Needs review** with **Above budget** and a **USD 45,000** difference. For practice, change the last field to `5000.00` and check again. With a current approval, the result becomes **All matched**. In a real campaign, correct the draft in the ad platform and export it again. Editing an exported file cannot fix an ad.

| Export requirement | Practical check |
| --- | --- |
| One row per account and campaign | Keep both IDs as text. Spreadsheets can round long IDs. Include all current approvals so a partial file does not produce missing rows. |
| One positive campaign budget per row | Use `daily` or `lifetime` and up to two decimal places in the account currency. Keep the same currency across the account. |
| 1–200 rows, at most 512 KiB | Use UTF-8 with comma, tab or semicolon delimiters and [supported headers](../site/lib/budget-import.ts). Remove comments, totals and unrelated columns before sharing. |
| Campaign scope | Exclude shared budgets, ad sets, ad groups and actual spend. Use the platform’s own controls for those. |

### Optional read-only Meta export

From the repository root, use [uv](https://docs.astral.sh/uv/) and an authorized `ads_read` token in 1Password. Substitute the account, currency, unused private output path and vault field. The [exporter](../scripts/pull_meta_budgets.py) can also receive `META_ACCESS_TOKEN` from a secret manager if you omit `--token-ref`. Keep token values out of commands, reports and the web form.

```bash
uv run --python 3.14 --frozen --no-env-file python -m scripts.pull_meta_budgets \
  --account 1234567890 --currency USD --output "$HOME/Downloads/current.csv" \
  --token-ref 'op://Agency/Meta/access_token'
```

The script reads the account and [Meta campaign records](https://developers.facebook.com/docs/marketing-api/reference/ad-account/campaigns/) and creates a local CSV for manual upload. Check the exported count and any skipped campaigns. Campaigns without a positive campaign-level budget are skipped, including those budgeted only at the ad-set level. A currency mismatch, ambiguous budget or more than 200 budget rows stops the export. Validate a first run against the account UI. Automated tests use simulated responses.

## 4. Decide and hand off

| Finding | Buyer’s next action |
| --- | --- |
| Matched | Continue the team’s normal launch review. Verify creative, targeting, schedule and the destination separately. |
| Above or below budget, currency changed or period changed | Hold launch. Restore the approved setting or request a new approval. Never net daily and lifetime amounts or different currencies. |
| Missing from export or no matching campaign | Confirm account, export filters and campaign IDs. Resolve the missing row or obtain approval for a new campaign. |
| Pending, expired, declined or revoked | Keep the campaign on hold until the client approves the exact plan. |

Open **History** and select the check. Choose **Export CSV** for the buyer and **Export JSON** for the reviewer. Save the original file alongside both. CSV shows the reasons and comparable differences. JSON keeps exact integer cents, the recorded decision, check time and the source CSV’s SHA-256 digest. These comparison reports are unsigned.

For a creative handoff, attach the [Aubric evaluation and signed campaign manifest](aubric.md) to the same launch ticket. The independent file checker covers the creative, copy and settings. The workspace compares campaign budgets. Neither changes a live ad.

## 5. Track lifetime budgets under one limit

Use the shared limit when a client has authorized a total for a group of campaigns. Agree on the total separately with the client. The workspace owner enters it. A campaign approval alone grants no authority to set a larger total. Keep daily budgets in the comparison workflow.

1. **Set the scope once.** Open **Shared limit → Set shared limit**. Confirm the client, currency and cap against the original plan. This limit is fixed for the workspace. Use a separate practice workspace for fictional cases.
2. **Choose what fits.** Include every account in one CSV. With multiple eligible campaigns, use **Prioritize** to include a specific campaign in the plan. The planner maximizes how many whole campaigns fit, then tries to cover the largest total. Its [recommendation](architecture.md#shared-limit-and-allocation) makes no reservations. Pick **Reserve** to hold each approved amount for ten minutes.
3. **Check again before launch.** Use the latest matching comparison, at most 15 minutes old, for both reservation and handoff. A newer comparison supersedes the earlier check. If the buyer is still preparing the campaign, use **Cancel hold**, compare a fresh export and reserve again.
4. **Record the handoff first.** Choose **Begin launch → Record handoff**. Confirm the workspace shows **Awaiting result** before the buyer acts in the platform. If the browser loses the response, refresh the workspace and inspect the existing reservation before retrying.
5. **Resolve the outcome.** Check the platform and record a non-sensitive ticket or transaction reference under **Resolve**. Choose **Confirmed** when the campaign launched or **Not launched** when there is evidence it failed. If the result is unknown, leave it unresolved. An unanswered handoff keeps the full amount unavailable even after expiry or revocation.

For the fictional Evergreen campaign, a USD 5,000 reservation leaves zero available against a USD 5,000 cap. Before any handoff, cancel the hold and verify the full amount returns. Use the isolated Juniper example to practice the missing-reply case without touching an ad account.

## 6. Let finance verify the record

To rehearse, open [the browser verifier](https://santashield.vercel.app/verify), choose **Try a fictional example** and check the USD 1,000 available balance. Choose **Change one cent** and confirm that verification fails. This exercise uses a disposable signing key.

1. The buyer chooses **Shared limit → Signed audit**. Share the downloaded JSON through the team’s private channel. Keep the workspace code with the buyer. The ordinary CSV and JSON comparison reports serve a different purpose.
2. Finance opens the verifier on a trusted deployment. Expand **Signing key** and confirm the 64-character public key separately with the operator. If your team keeps a trusted key, enter that value. Select the signed audit and, if available, the last verified audit for this workspace. Choose **Verify audit**.
3. Check the client, currency, shared limit and four balances against the plan and launch records. Expand a campaign to see its IDs, timestamps and any outcome reference. For an audit with reservations, select **Check an original campaign CSV** to see how many reservations used those exact bytes. Even a change to line endings affects the match. All selected files stay on the device.
4. Use **Print summary** for the meeting. Archive the verified JSON for the next review. If verification fails, keep the originals, confirm the issuer key and compare the history with the buyer before relying on the figures. An [independent offline check](architecture.md#verify-a-release) is available for investigation.

Confirmed amounts represent commitments. Reconcile actual spend separately with the platform. The signature covers the server’s record of the buyer’s report. Retain independent platform evidence.

## 7. Decide whether to continue

For each launch, record the ordinary review result **before** showing the workspace result. A lead checks both against the original plan, the approver’s response and a fresh platform readback. Resolve disagreements before launch.

- Record eligible and successfully imported campaigns, confirmed errors found only by each method, false holds and extra minutes per launch.
- Ask a second person to reconstruct reserved, unresolved, confirmed and remaining amounts from the signed audit. Log any disagreement with the platform record and how long it took to resolve.
- Test a one-cent change, a daily/lifetime swap, a missing approved campaign and a revoked approval using copies of fictional exports. Track these separately from real findings.
- Agree on the acceptable added time and false-hold rate before starting. Stop expansion if any incorrect budget passes. If real launches contain no discrepancies, report that limitation. Avoid counting budget differences as savings.

Keep records only as agreed. A workspace holds 100 campaign versions and up to 30 recent checks within 3 MiB, so older reports may disappear sooner. The separate release history allows 100 reservations, including cancelled and expired ones. Save needed records promptly. Resolve open handoffs before closing the pilot. **Workspace settings → Delete workspace** requires its access code and ends in-app access to the records and links. Handle downloaded copies and any provider backups separately.
