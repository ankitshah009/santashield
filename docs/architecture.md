# How SantaShield checks a launch

The reviewer signs a specific ad. The publisher stores a version that can change. The exchange records orders that took effect. SantaShield compares these records before activation and again when reconciling spend.

| Component | Desktop | Hosted review |
| --- | --- | --- |
| Campaign state | FastAPI and SQLite, one running service | A server-authenticated snapshot held by one browser profile |
| Cross-tab edits | Long polling and a locked revision check | Web Locks and storage events |
| Activation | Live mode reads the operator’s 1Password field after a match | Simulator transition only |
| Shared budget | Four concurrent worker processes and two SQLite stores | Three signed snapshots of a previously executed race |
| Evidence | Browser verification, Python CLI, operator and finance signing | Browser verification, per-session publisher proof and operator receipt inspector |

## Desktop launch and settlement

[`./preview/run`](../preview/run) starts a Next.js 16 App Router application with React 19 and a Python 3.14 FastAPI service. The user opens the Next.js origin on loopback port 8130. The server authenticates requests to the internal loopback API. Keep both processes on the operator’s machine.

```mermaid
flowchart TB
    subgraph browser["Browser"]
        desk["React launch desk"]
        files["Selected export files"] --> web["Web Crypto verification"]
        pin["Trusted reviewer key"] --> web
    end
    subgraph host["Operator’s machine"]
        next["Next.js App Router"]
        api["FastAPI coordinator"]
        approval["Signed campaign manifest"]
        publisher["Publisher simulator · in-memory SQLite"]
        history["Signed revision history"]
        buyers["Four buyer processes"]
        ledger["Budget ledger · SQLite"]
        exchange["Exchange receipts · SQLite"]
        audit["Reconciliation and signed audit"]
        signer["Local Ed25519 signer"]

        next -->|Authenticated request| api
        approval --> publisher
        api <-->|Read and compare revisions| publisher
        publisher --> history
        api --> buyers -->|Reserve cents| ledger
        approval -->|Set cap| ledger
        ledger -->|Worker with signed ticket| exchange
        ledger --> audit
        exchange --> audit
        signer -->|Live activation authorization| publisher
        audit -->|Eligible closeout| signer
    end
    desk <-->|Same origin| next
    api <-->|Consented draft| grok["xAI · Grok"]
    vault["1Password CLI"] -->|Read configured field| signer
```

The file checker has no upload step. The publisher and budget race share a signed sample approval but run separately. Activating the simulator places no orders.

The [launcher](../preview/serve.py) binds an ephemeral API port before starting Next.js. It passes the port and a new random bridge token to that process. The [bridge](../site/lib/bridge.ts) forwards only named resources and actions, using its own headers and the original request bytes. FastAPI checks the token and rejects ambiguous JSON, including duplicate fields. No vault field reference comes from the browser.

## Hosted review on Vercel

The [hosted example](https://santashield.vercel.app/) runs the [Next.js reviewer](../site/lib/hosted.ts) with a fictional campaign. The deployed bundle contains the signed example, browser assets and a recorded race. It has no route to the desktop signing service. Only use fictional text when editing the hosted campaign. Edits travel to the server.

1. **Open a session.** Choosing **Review flagged ad** issues a time-limited, signed, host-bound cookie for the reviewer role. It is a guest session. The [operator page](../site/app/operator/page.tsx) separately enforces the operator role before presenting the [receipt verifier](../site/lib/receipts.ts). Receipt files and the public keys supplied for verification stay in the browser.
2. **Read the campaign.** The server verifies the sample approval, both file hashes and the settings. It creates the changed budget and returns an AES-256-GCM encrypted snapshot bound to the campaign and session. The [browser](../site/lib/browser-session.ts) keeps that snapshot, revision and expiry in local storage.
3. **Save in a second tab.** Web Locks serialize edits in the same browser profile. A storage event wakes the review tab. The server authenticates the supplied snapshot, compares the revision and computes the next decision. The review link alone cannot move a session to another device.
4. **Export a proof.** The server signs the ordered history with a per-session Ed25519 key. The witness key and snapshot key use separate derivations. Save the witness public key with your verification records before signing out.

Authentication detects changes to the encrypted snapshot. A user who saved an older valid snapshot can still restore it or create another branch of history. The hosted example has no durable latest-revision registry. Keep spending and approval decisions in a system that enforces a single authoritative history. A hosted sign-in grants no vault access.

### Prepare a deployment

From the checkout, stage an isolated directory with the [deployment builder](../scripts/stage_vercel.py). It copies only reviewed Next.js source paths and fixed public assets. It checks the approval against the bundled files, runs the budget race in a temporary directory and verifies each signed snapshot before writing the example.

```bash
uv run --python 3.14 --frozen python -m scripts.stage_vercel
```

Use the printed directory as the Vercel project root and configure these server-side values in the deployment environment. Keep the original checkout, `.env`, vault references, desktop databases and signing secrets private.

| Setting | Purpose |
| --- | --- |
| `SANTA_HOSTED=1` | Selects the hosted application at build time and runtime. |
| `SANTA_SESSION_SECRET` | A fresh, high-entropy random secret of at least 32 characters. Rotating it invalidates existing sessions and their snapshots. |
| `SANTA_OPERATOR_HASH` | Optional lowercase SHA-256 hex digest of a separately generated, high-entropy operator access code. Omit to disable code access. |
| `WORKOS_CLIENT_ID`, `WORKOS_API_KEY`, `WORKOS_REDIRECT_URI` | Optional WorkOS sign-in. Register the exact callback `https://your-host/auth/callback` and set the redirect URI to the same address. |
| `SANTA_OPERATOR_EMAILS` | Comma-separated list of verified WorkOS addresses eligible for the operator role. Other accepted WorkOS sign-ins receive reviewer access. |

The [login handlers](../site/lib/auth.ts) use a one-hour cookie with `Secure`, `HttpOnly` and `SameSite=Strict`. Signing out clears the SantaShield session in that browser. It leaves any WorkOS provider session separate. A shared operator code grants a role to anyone holding that code. Use individual identities when attribution matters. WorkOS was exercised with mocked responses. The demo has no connected WorkOS tenant.

## Desktop publisher state and concurrent edits

The [engine](../preview/engine.py) verifies the [sample manifest](../preview/manifest.json) against its configured Ed25519 public key and checks the bundled campaign files. The approval binds the evaluation ID and verdict to the exact launch scope.

| Compared value | Equality rule |
| --- | --- |
| Creative and copy | SHA-256 of the original bytes. A trailing newline in UTF-8 copy changes its digest. |
| Platform, market, destination, ad account, currency and evaluation ID | Exact string values. A URL’s query order and trailing slash matter. |
| Budget | Positive integer cents. Even a smaller amount needs a matching approval. |

Each edit creates a revision. A mismatch pauses the simulator. A matching edit or restoration leaves it **ready** and inactive. The second tab uses a long poll to see changes. The server enforces the decision even if the tab has stale data.

For live activation the server checks the saved revision, then requests an [operator signature](../preview/activation.py) over the publisher ID, current and next revisions, manifest digest, evaluation ID, budget, currency and timestamp. Before activation, the engine rechecks the current state and verifies that authorization under the same lock as the transition. An edit during the vault prompt invalidates the earlier decision. Two activations of one ready revision cannot both win.

A separate [witness](../preview/proof.py) hashes each ordered event with its index and the previous hash. It signs the snapshot, event count and final hash. The [browser verifier](../site/lib/proof.ts) checks the approval, witness signature, event order, recorded differences and final state. A valid history can describe a **paused** launch.

## Why a crash leaves money reserved

The [race coordinator](../preview/race.py) gives each exercise a fresh pool. Four [worker processes](../preview/worker.py) wait at a barrier, then submit $2,000 requests against the same signed $5,000 cap. Scheduling determines which buyers win.

| Moment | Ledger committed | Held | Exchange total | Receipts |
| --- | ---: | ---: | ---: | ---: |
| Two orders fit, two are refused | $0 | $4,000 | $0 | 0 |
| Second worker exits after delivery, before acknowledgement | $2,000 | $2,000 | $4,000 | 2 |
| Replacement worker recovers the receipt | $4,000 | $0 | $4,000 | 2 |
| Approval revoked, new $1 request refused | $4,000 | $0 | $4,000 | 2 |

1. **Reserve.** The [ledger](../preview/ledger.py) serializes writes with SQLite `BEGIN IMMEDIATE`. Each `(pool, request_id)` has one decision. Committed plus reserved cents cannot exceed the cap. A repeat with a changed buyer or amount fails.
2. **Deliver.** The coordinator issues a short-lived signed ticket. The [exchange](../preview/exchange.py) checks its signature, scope, expiry and remaining budget before recording a new delivery. It keeps a separate database. For a matching retry it returns the existing receipt.
3. **Recover.** A lease gives a worker temporary authority to settle. Its expiry leaves the reservation intact. A replacement gets a fresh token and ticket for the original request. The old token can no longer settle the order.
4. **Reconcile.** [Reconciliation](../preview/reconcile.py) compares individual orders and receipts as well as totals. A matching delivery with a missing acknowledgement is pending. A conflicting receipt blocks closeout. After recovery, revocation prevents a new delivery even with a ticket signed before revocation.

Each SQLite file commits independently. Holding the $2,000 during the gap prevents another buyer from spending funds the exchange already recorded.

## Signatures and keys

Use different generated 1Password fields for operator authorization and finance. Each should have at least 32 bytes of randomness. Set `SANTASHIELD_OP_REF` and `SANTASHIELD_CLOSEOUT_REF` to field references. The [provider](../santashield/providers.py) invokes `op read` and derives an Ed25519 key in server process memory. The vault supplies the secret. The local process signs.

| Artifact | What is authenticated | Required public keys |
| --- | --- | --- |
| [Campaign manifest](../santashield/ad_signer.py) | Original approval and scope | Reviewer |
| [Activation receipt](../preview/activation.py) | Authority to activate a particular revision | Reviewer, operator |
| [Publisher proof](../preview/proof.py) | Readback and ordered history at export | Reviewer, witness |
| [Budget audit](../preview/audit.py) | Ledger snapshot, exchange receipts and reconciliation | Reviewer, auditor |
| [Finance closeout](../preview/seal.py) | Countersignature over the complete revoked, balanced audit | Reviewer, auditor, finance |

The browser sends the pool and audit signature to request a closeout. The [server](../preview/app.py) retrieves the original audit, rereads both stores and rejects changes. The signer requires verified signatures, revocation, at least one delivery, zero reservations and no unexplained difference. The ordinary audit remains exportable if signing fails.

Obtain public keys through a separate authenticated channel. For rehearsal, open **Signature → Witness and auditor public keys** to see the current keys. Save them before signing out or restarting. The bundled example key covers the fictional approval. The following commands assume the activation and publisher records are saved as `activation.json` and `proof.json`.

```bash
uv run --python 3.14 python -m preview.activation activation.json \
  --signer-key "$OPERATOR_PUBLIC_KEY" --approval-key "$APPROVAL_PUBLIC_KEY"

uv run --python 3.14 python -m preview.proof proof.json \
  --public-key "$WITNESS_PUBLIC_KEY" --approval-key "$APPROVAL_PUBLIC_KEY"

uv run --python 3.14 python -m preview.audit SantaShield-revoked-audit.json \
  --public-key "$AUDIT_PUBLIC_KEY" --approval-key "$APPROVAL_PUBLIC_KEY"

uv run --python 3.14 python -m preview.seal SantaShield-closeout.json \
  --auditor-key "$AUDIT_PUBLIC_KEY" --signer-key "$FINANCE_PUBLIC_KEY" \
  --approval-key "$APPROVAL_PUBLIC_KEY"
```

## Trust boundaries and failure cases

| Boundary | What the design enforces | What still depends on the operator |
| --- | --- | --- |
| Browser to service | The internal API authenticates the local server. Revision checks and approval comparisons run in Python. | This is a single-user workstation. Protect the local account, browser, processes, disk and clock. Keep session links and audit exports private. |
| Grok to editor | [Draft proposals](../preview/instructions.py) have no tools and can change only copy or integer budget. A person must save the edit. | Live drafting sends the note and sample copy and budget to xAI. Use fictional notes. A model response cannot establish approval. |
| Files to platform | The [file checker](../site/lib/files.ts) validates the pinned signature, two byte hashes and all seven settings locally. The [portfolio registry](portfolio.md) can block reused approvals across jobs sharing one database. | Review the exact files being uploaded. Later edits, URL content changes and platform acceptance need separate monitoring. |
| Local stores to external systems | A retry can recover the same simulated receipt. The audit describes a particular snapshot. | Each new exercise gets a new pool. A real exchange must enforce one budget identity per approval and deduplicate deliveries at the destination. |
| Evidence to verifier | A trusted signature detects changed signed data. | An older valid snapshot can be replayed. To establish freshness, compare with a trusted latest revision or independent checkpoint. A signature alone cannot prove where the private key was stored. |

On desktop, publisher sessions, witness keys and auditor keys last for one server process. The budget databases and simulator ticket issuer seed persist under `.local/budget/`. Keep this directory private. Its contents grant authority within the simulator.

## Reproduce the evidence

```bash
uv sync --python 3.14 --frozen
uv run --python 3.14 pytest -n auto -q
uv run --python 3.14 python -m scripts.preview_drill
uv run --python 3.14 python -m scripts.campaign_drill
uv run --python 3.14 python -m scripts.budget_drill
```

The drills write `publisher-drill.md`, `campaign-drill.md` and `budget-drill.md` under `artifacts/`. The recorded 18-process run submitted 256 distinct $39 bids twice. The ledger accepted 128 and denied 128. Reconciliation identified a $39 gap after a worker exited. Recovery left 128 receipts totaling $4,992, with $8 remaining. Process scheduling and timing vary by host.

The [CI workflow](../.github/workflows/verify.yml) also builds, lints and type-checks the site. The [receipt check](../scripts/check_receipts.py) generates valid and altered Python records and verifies the decisions in Web Crypto.

```bash
(cd site && npm ci && npm run build && npm run lint && npm run typecheck)
uv run --python 3.14 --frozen python -m scripts.check_receipts
```

For browser checks, start `PORT=8131 ./preview/run offline`. In another terminal, run the commands below. Use Chrome on macOS or install Chromium with `uv run --python 3.14 --frozen playwright install chromium`.

```bash
uv run --python 3.14 --frozen --no-sync python -m scripts.check_preview &
publisher=$!
uv run --python 3.14 --frozen --no-sync python -m scripts.check_tools &
tools=$!
result=0
wait "$publisher" || result=1
wait "$tools" || result=1
test "$result" -eq 0
```

Each check runs four viewports in parallel. The publisher check exercises two tabs and verifies the downloaded history. The tools check submits local files, alters an export and verifies the signed budget audits.

The [hosted check](../scripts/check_hosted.py) exercises sign-in, session isolation, two-tab edits, independent proof verification, the signed budget replay and logout. It uses synthetic data. Replace the origin below with a loopback stage URL to test a private build.

```bash
uv run --python 3.14 --frozen python -m scripts.check_hosted https://santashield.vercel.app
```
