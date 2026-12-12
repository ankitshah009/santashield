# Did the approved ad make it to launch?

The evaluation says **Ship**. Someone then adds “Guaranteed delivery by Christmas” to a $5,000 holiday ad. Does the approval cover that promise?

## Try the sample

1. Run `./demo` and open [Campaign check](http://127.0.0.1:8125/campaign). **New claim** is selected. Open **Aubric · Sample evaluation** to compare the approved copy.
2. Click **Check against approval**. The new promise requires fresh review and produces zero signing requests. **Edit draft** lets you try **URL swap** and **10× spend**. Both block launch.
3. Choose **Restore & recheck** to discard all edits. Inspect the account, market and budget. **Confirm & sign** within two minutes, then **Download manifest**. Each successful review permits one signing attempt.

This example uses a fictional local evaluation and a temporary Ed25519 key. Nothing goes live.

## Pilot with one reviewer and one media buyer

Start alongside the buyer’s existing checks for one campaign, one platform and one market. Compare decisions and review times. Investigate every unexpected pass or unnecessary block before relying on the result.

### Reviewer · Prepare the approval

Keep the approved `creative.png`, exact UTF-8 `copy.txt` and [clearance.json](../examples/campaign/clearance.json) in a reviewer-controlled directory separate from the buyer’s files.

| Field in `clearance.json` | Source |
| --- | --- |
| `data.evaluation_id`, `data.verdict` | [Aubric evaluation](https://aubric.ai/docs/api). Only `pass` (Ship) can proceed. `revise` (Fix) holds the draft and `block` stops it. |
| `approval.platform`, `approval.market` | The original request’s `evaluation_scope.platform` and one reviewed market from `evaluation_scope.markets`. |
| `approval.creative_sha256`, `approval.copy_sha256` | Lowercase hashes from `shasum -a 256 creative.png copy.txt` in the approval directory. Preserve line endings and spaces. |
| `approval.destination`, `approval.ad_account`, `approval.budget_cents`, `approval.currency` | The media owner’s HTTPS URL, ad account, positive integer budget in cents and `USD`. |

Confirm that these files are the ones evaluated. A URL alone cannot establish which bytes were reviewed. From the project root on a trusted machine, run the server with the approval directory.

```bash
SANTASHIELD_CAMPAIGN_DIR=/absolute/path/to/approval ./demo
```

**Operator export** opens on the approved version without presets. Use **Swap image** and enter the buyer’s proposed copy and settings. Leave instructions blank offline. Optional Grok API review sends only the fictional note to xAI. A nonempty note without a valid assessment prevents signing.

If a change is intentional, request a new evaluation and approval. Sign only the version the buyer will use.

### Buyer · Verify the final files

Obtain the signed `manifest.json` and the reviewer’s trusted 64-character Ed25519 public key in hex. Confirm the key through a separate authenticated channel and set `TRUSTED_PUBLIC_KEY`. Never derive that trust from the manifest under review. Local keys change on restart.

Save the planned settings from the buyer’s actual export as `final/launch.json` using exactly the seven [example fields](../examples/campaign/launch.json). Copying the approval values would leave the buyer’s changes unchecked.

```bash
uv run --python 3.14 python -m scripts.verify_launch manifest.json \
  --public-key "$TRUSTED_PUBLIC_KEY" \
  --creative final/creative.png \
  --copy final/copy.txt \
  --settings final/launch.json
```

For the bundled sample, replace `final/` with `examples/campaign/`. Exit 0 means the pinned signature, both hashes and all seven settings match. Stop on any other result. Recheck after edits, including a re-export or added newline.

To check only the signed record, run `uv run --python 3.14 python -m santashield.ad_signer manifest.json --public-key "$TRUSTED_PUBLIC_KEY"`.

## Optional read-only Aubric lookup

For an existing evaluation, supply `AUBRIC_PLATFORM_URL` and `AUBRIC_API_KEY` through the operator’s secret manager. Use the organization’s verified HTTPS origin without a path and a key scoped to `sessions:read`. For a 1Password Environment containing those two variables, run the following.

```bash
op run --environment YOUR_ENVIRONMENT_ID -- env \
  SANTASHIELD_CAMPAIGN_DIR=/absolute/path/to/approval \
  SANTASHIELD_LIVE_AUBRIC=1 ./demo
```

The server [retrieves the report](https://aubric.ai/integrations) via `GET /v1/sessions/evaluations/{evaluation_id}` during review and before signing. Redirects, failures or conflicting IDs or verdicts prevent signing. Live access remains unverified.

The reviewer still owns the file hashes and launch settings. The lookup cannot detect a newer review under a different ID. The offline check cannot detect revocation, a later platform edit or changed landing page content. The buyer retains launch authority.

## Reproduce the synthetic drill

Run `uv run --python 3.14 python -m scripts.campaign_drill` to generate `artifacts/campaign-drill.md`. **10/10 expected decisions and reasons matched.** Both unchanged exports passed, including a renamed image. All eight individual changes were blocked, including a budget jump from $5,000 to $50,000. This local drill made no API calls, published no ads and measured no real savings.
