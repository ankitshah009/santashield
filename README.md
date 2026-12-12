# SantaShield

**One agent. One job. Sign only the version the team approved.**

Someone posing as Santa wants to reroute $500 for 100 toys. SantaShield catches the changed account, retrieves the original order and signs a sandbox release. The same check protects a media buyer when someone adds a promise to an ad after review.

[Stage script](docs/pitch.md) · [Aubric buyer pilot](docs/aubric.md) · [Submission](docs/submission.md) · [Event notes](docs/event.md)

## Start the demo

Install [uv](https://docs.astral.sh/uv/), run `./demo` from the project root and open the [Workshop inbox](http://127.0.0.1:8125) in Chrome. The launcher uses Python 3.14 and the frozen lockfile. After initial setup, the default demo runs offline.

| Start command | Port | Workshop reviewer | Signing key |
| --- | --- | --- | --- |
| `./demo` | 8125 | Local rules | Temporary Ed25519 key |
| `./demo grok-cli` | 8126 | Signed-in Grok CLI | Temporary key |
| `./demo xai` | 8127 | Grok API | Temporary key |
| `PORT=8128 ./demo xai 1password` | 8128 | Grok API | Derived from a dedicated 1Password secret |

The recorded Grok demo uses a local key. Live 1Password and Aubric API access remain unverified.

## Give the one-minute demo

1. **Santa’s reroute → Verify order** reveals a look-alike sender and a changed account digit. Point to **0 signing requests**.
2. **Rescue original order** discards the message, rechecks the trusted order and signs once. **Receipt** downloads the JSON.
3. **Change one digit** breaks the signature on a copy. **Restore digit** verifies the original. **Check for duplicate** reuses the receipt.
4. Open **Judge challenge → One digit off**. Let a judge change only the account. A safe message cannot override the ledger.

In the workshop, press **F** for presentation mode. **Space** advances through verification, rescue, changing a digit and restoring it. Wait for each result. **1–4** select orders, **J** opens Judge challenge, **A** opens Activity, **R** starts a fresh session and **?** shows shortcuts.

Press **R**, then **Run inbox → Run four orders**. The agent checks four presets concurrently, rescues eligible originals and holds the $2,400 rush order. Expect 300 toys released offline and zero more on a repeat in that session.

## Show the business handoff

Open [Campaign check](http://127.0.0.1:8125/campaign). **New claim** adds “Guaranteed delivery by Christmas” to a $5,000 ad after a fictional **Ship** recommendation. Choose **Check against approval → Restore & recheck → Confirm & sign → Download manifest**. The [Aubric pilot guide](docs/aubric.md) shows how the buyer verifies the final files and settings.

The synthetic drill matched **10/10 expected outcomes**. Both unchanged exports passed. All eight altered exports were blocked. The drill measures no real savings.

## Optional providers

- **[Grok API](https://docs.grok.com/developers/model-capabilities/text/structured-outputs)** reviews the fictional message and returns a risk assessment with a direct quote. The launcher accepts `XAI_API_KEY` from the environment, the ignored project `.env` or a hidden prompt if the file is absent. `XAI_MODEL` defaults to `grok-4.7`. Live calls consume credits.
- **[Grok CLI](https://docs.grok.com/build/cli/headless-scripting)** runs one restricted turn in a temporary directory. Global settings and session retention may apply.
- **[1Password CLI](https://www.1password.dev/cli/reference/commands/read)** needs an integrated desktop account or a scoped service account. Store a new random 48-character signing secret at `op://SantaShield/Orders/password` or override `SANTASHIELD_OP_REF`. Only an approved new order or confirmed campaign triggers a read. The app derives a key in memory and signs locally. Restart after key rotation.

For [1Password Environments](https://www.1password.dev/cli/reference/commands/run), inject only `XAI_API_KEY` and leave `SANTASHIELD_OP_REF` unset in the parent shell to avoid reading it early.

```bash
op run --environment YOUR_ENVIRONMENT_ID -- env PORT=8128 ./demo xai 1password
```

## Reproduce the checks

```bash
uv sync --python 3.14 --frozen
uv run --python 3.14 --offline --frozen --no-sync python -B -m scripts.doctor
uv run --python 3.14 pytest -n auto -q
uv run --python 3.14 ruff check santashield tests scripts
uv run --python 3.14 python -m scripts.evaluate
uv run --python 3.14 python -m scripts.campaign_drill
uv run --python 3.14 scripts/package.py
```

The doctor checks configuration without testing credentials. The drills write reports under `artifacts/`. With `./demo` on port 8125, use Chrome on macOS or install Chromium with `uv run --python 3.14 playwright install chromium`.

```bash
uv run --python 3.14 scripts/check_ui.py
uv run --python 3.14 scripts/check_campaign.py
uv run --python 3.14 scripts/capture.py --inbox --out artifacts/inbox-demo
uv run --python 3.14 scripts/capture.py --campaign --out artifacts/campaign-demo
```

Run `uv run --python 3.14 scripts/rehearse.py --live` for two live messages on port 8127. To check a downloaded receipt, supply an independently trusted key.

```bash
uv run --python 3.14 python -m santashield.verify NP-042-receipt.json --public-key "$TRUSTED_PUBLIC_KEY"
uv run --python 3.14 python -m scripts.export_proof NP-042-receipt.json
```

The exported HTML checks integrity offline with the bundled key. Share synthetic receipts only.

## Scope

Keep the server on loopback. It lacks public authentication and tenant isolation. The workshop compares fictional sender strings and enforces a $1,000 limit. SQLite records checks and signing attempts. Duplicate protection resets on reload. No payments, shipments or ad launches occur.

Bundled fonts and icons include their [DM Sans](santashield/static/dm-sans-LICENSE.txt), [Fraunces](santashield/static/fraunces-LICENSE.txt) and [Lucide](santashield/static/lucide-LICENSE.txt) licenses.
