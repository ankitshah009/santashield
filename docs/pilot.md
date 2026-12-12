# Run a campaign budget pilot

**Can a second person reproduce the launch decision from the client’s approval and a fresh export?** Test that with one buyer and one client approver over two weeks. Keep the agency’s current launch review in place while a lead compares decisions.

Start with the fictional campaign below. For client work, agree on who can see the records, where to store reports and when to remove them. A workspace sends the CSV to the server for comparison. Use only fields the team has permission to share.

## 1. Record the plan

1. The buyer [opens a workspace](https://santashield.vercel.app/workspace) and saves its reusable access code in a password manager. The app displays the code once. Anyone with it can manage the workspace. There is no email reset.
2. Choose one client, platform and account. Use the **client’s media plan** for the amount, currency and period. Copy the **account ID and campaign ID** from the draft campaign. A campaign needs both IDs before a check is possible.
3. Choose **Request approval**. For practice, enter Evergreen Toys, Holiday collection, account `1234567890`, campaign `9876543210`, **USD 5,000 lifetime**. Pick a future UTC end date. Choose **Create approval link**.

The account and campaign IDs identify each row. The app shows the names for context. A rename alone passes, and a matching name under another account fails. Separate platforms into different workspaces because the ID pair has no platform field.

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

Open **Comparison history** and select the check. Choose **Export CSV** for the buyer and **Export JSON** for the reviewer. Save the original file alongside both. CSV shows the reasons and comparable differences. JSON keeps exact integer cents, the recorded decision, check time and the source CSV’s SHA-256 digest. A digest helps identify a file. The reports are unsigned, and neither report proves who approved or what an ad platform served.

For a creative handoff, attach the [Aubric evaluation and signed campaign manifest](aubric.md) to the same launch ticket. The independent file checker covers the creative, copy and settings. The workspace compares campaign budgets. Neither changes a live ad.

## 5. Decide whether to continue

For each launch, record the ordinary review result **before** showing the workspace result. A lead checks both against the original plan, the approver’s response and a fresh platform readback. Resolve disagreements before launch.

- Record eligible and successfully imported campaigns, confirmed errors found only by each method, false holds and extra minutes per launch.
- Test a one-cent change, a daily/lifetime swap, a missing approved campaign and a revoked approval using copies of fictional exports. Track these separately from real findings.
- Agree on the acceptable added time and false-hold rate before starting. Stop expansion if any incorrect budget passes. If real launches contain no discrepancies, report that limitation. Avoid counting budget differences as savings.

Keep records only as agreed. A workspace holds 100 campaign versions and up to 30 recent checks within 3 MiB, so older reports may disappear sooner. Save needed records promptly. **Workspace settings → Delete workspace** requires its access code and ends in-app access to the records and links. Handle downloaded copies and any provider backups separately.
