# Check a batch of campaign exports

Before a media buyer uploads a batch, check every export against the same reviewer’s trusted Ed25519 public key. The default command is read-only and prints one JSON report. Neither mode makes network requests, uploads ads or spends money.

## Prepare a batch

Obtain the 64-character hexadecimal public key separately from the reviewer. Set `TRUSTED_PUBLIC_KEY` in the shell or CI environment. Use a separate batch for each reviewer key.

Put each campaign in its own immediate subdirectory of `exports/`. Each needs four regular files.

| File | Source |
| --- | --- |
| `manifest.json` | Reviewer’s signed [campaign approval](aubric.md) |
| `creative.png` | Final exported image, byte for byte |
| `copy.txt` | Final UTF-8 copy, including any trailing newline |
| `launch.json` | Buyer’s actual settings in the [seven-field format](../examples/campaign/launch.json), with an integer USD budget in cents |

Use a stable export directory while checking. Ordinary files at the root are ignored. Subdirectories are checked in bytewise filename order, without recursion. Use a physical directory path with no symlinks. A linked campaign directory or a missing, linked or nonregular input holds that export.

From the project root, run

```bash
uv run --python 3.14 python -m scripts.portfolio exports \
  --public-key "$TRUSTED_PUBLIC_KEY"
```

## Read the CI result

| Exit | Meaning |
| --- | --- |
| 0 | Every export matched. In registry mode, also check `claim` before proceeding. |
| 1 | At least one export needs manual review. |
| 2 | Invalid arguments, malformed key, unavailable registry, or inaccessible or empty batch. The result is `{"error":"invalid_input"}`. |

`total`, `ready` and `held` count exports. Each entry in `exports` gives a one-based `index`, `status` and fixed `reasons` such as `changed_copy` or `changed_budget_cents`. Folder names, file contents, identifiers and keys stay out of the report.

Every occurrence of a repeated verified signature or evaluation ID is held, even when one copy also has a file mismatch. `reused_clearances` and `reused_evaluations` count distinct repeated groups. A legitimate multi-market reuse still needs a reviewer.

`ready_cents` and `held_cents` count each verified signed clearance once. Two copies of a $5,000 clearance produce two holds and 500,000 held cents. Different signatures for the same evaluation each contribute their own budget. `unverified` counts held exports without a verified approval, whose amounts are excluded.

## Claim approvals across batches

The default check sees only this batch. To prevent reuse across upload attempts, supply **both** flags immediately before upload. Give every job on one trusted host the same dedicated registry in a private, persistent directory. Keep it outside the export tree.

```bash
uv run --python 3.14 python -m scripts.portfolio exports \
  --public-key "$TRUSTED_PUBLIC_KEY" \
  --registry ./claims.sqlite3 --batch-id "$UPLOAD_JOB_ID"
```

Use a unique batch ID per intended upload and retain it for retries. SQLite serializes claims with `BEGIN IMMEDIATE`. The registry records SHA-256 hashes of batch IDs, verified content and reviewer-scoped signatures and evaluation IDs. Keep the database protected because predictable IDs can be guessed.

| JSON `claim` | Exit | What to do |
| --- | ---: | --- |
| `claimed` | 0 | This job claimed every approval atomically. Proceed once with these exact files. |
| `replayed` | 0 | The same ID already claimed identical verified files. Check the previous upload’s outcome before retrying. |
| `held` | 1 | Stop. Nothing new was claimed. Inspect the reasons and resolve the whole batch. |

Changing any file byte under a claimed batch ID prevents a replay. Folder names and order do not matter. A new ID cannot claim a previously used clearance or a re-signed evaluation from the same reviewer key. Other exports in a refused batch show `batch_held`.

Claims never release automatically, even after a failed upload. The platform needs its own duplicate protection. A different registry, a restored backup or a rotated reviewer key can miss earlier claims. The check cannot establish approval freshness, reserve funds or confirm what a platform published.
