# How SantaShield checks a launch

The buyer workspace compares campaign rows with client approvals, reserves capacity under one shared limit and records the outcome of each manual launch. The server signs the release history for offline verification. A separate creative checker and publisher simulator demonstrate how an Aubric approval can follow an ad into launch review.

[![Campaign approvals and CSV comparisons feed the hosted release ledger. The desktop simulator checks a signed creative separately.](architecture.svg)](architecture.svg)

The hosted workspace receives the campaign CSV when the buyer submits it. The [optional Meta exporter](../scripts/pull_meta_budgets.py) runs on the buyer’s machine, so the access token stays there. The buyer retains control of the ad account throughout.

## Campaign budget workspaces

The [buyer workspace](../site/app/workspace/Register.tsx) and [client review](../site/app/approve/page.tsx) use a dedicated [Next.js API](../site/app/workspace/api/route.ts). They can operate without a reviewer session, WorkOS, Grok or a desktop vault.

```mermaid
sequenceDiagram
    participant Buyer
    participant API as Next.js workspace API
    participant Store as Private encrypted store
    participant Client
    Buyer->>API: Propose a budget from the media plan
    API->>Store: Save the plan and a hash of the invitation
    API-->>Buyer: One-use link for this plan
    Buyer->>Client: Share the link privately
    Client->>API: Inspect one campaign and submit a decision
    API->>Store: Record decision and consume link if version still matches
    Buyer->>API: Submit campaign CSV
    API->>Store: Read current plans and decisions
    API->>Store: Conditionally save comparison and source digest
    API-->>Buyer: Report with matched rows and reasons for review
```

1. **Workspace access.** The [access layer](../site/lib/register-auth.ts) generates a 256-bit bearer code. The response presents it once. Its SHA-256 digest identifies the workspace. A host-only, Secure, HttpOnly, SameSite=Strict cookie holds the code for up to 30 days. Sign-out clears that browser’s cookie. The code still works for sign-in. Workspace creation uses shared daily limits of 12 per address and 500 overall.
2. **One decision.** The [engine](../site/lib/register-engine.ts) binds a random link token to the request fields and deadline. The URL fragment is removed from browser history on opening. The client submits the token in the request body. A replacement invalidates the previous link. A decision consumes it. The issuing browser cannot decide while signed in to that workspace. A forwarded link or a second profile can still act, and the reviewer’s name is self-reported.
3. **Comparison.** Both browser and server [parse the CSV](../site/lib/budget-import.ts). The preview stays on the device. Submitting sends the full file. The server independently checks its rows, hashes the original UTF-8 bytes and matches normalized account and campaign IDs. Currency, daily or lifetime period and integer cents must match a current approval. A missing approved row is an exception. Names are descriptive. [CSV and JSON exports](../site/lib/check-export.ts) reflect that point in time. Neither carries a digital signature.
4. **Persistence.** The [store](../site/lib/register-store.ts) uses an opaque object name and an AES-256-GCM key derived for each workspace with HKDF-SHA256. The path is authenticated alongside the encrypted data. The API reads approvals, comparisons and release events from the same record. An update succeeds only against the version it read. A conflicting write requires a refresh. The API can decrypt the record and discards the raw CSV after processing.
5. **Retention.** A workspace supports 100 campaign versions and up to 30 recent comparisons within 3 MiB, dropping older checks as needed. The release ledger has its own 768 KiB allowance. Deletion requires a signed-in workspace and the matching code. A conditional write replaces the record with an encrypted deletion marker. Access codes and invitation links then stop working. Downloaded reports and any provider backups have separate lifecycles.

## Shared limit and allocation

An agency can approve campaigns in different ad accounts against one client commitment. The [release engine](../site/lib/release-engine.ts) accepts one fixed limit per workspace for one client and currency. Daily budgets can be compared but cannot reserve a lifetime amount. Each reservation covers the entire approved campaign. A second workspace has an independent limit, so assign one authoritative workspace to a commitment.

**Eligibility.** Client names are case-sensitive after Unicode NFC normalization and collapsing whitespace. At reservation and again before handoff, the server checks the client, currency, approval version, UTC end date and a matching row in the latest comparison. The check must follow the approval and be at most 15 minutes old. A newer comparison supersedes the old check. The 15 minutes measure time since comparison. Uploading an old file today cannot establish that its settings are current.

**Planning.** The [allocator](../site/lib/allocate.ts) takes up to 100 eligible campaigns and the remaining cents. An optional priority campaign consumes capacity first. Sorting the rest by price proves how many can fit. For that count, a branch-and-bound search tries to cover the largest approved amount. A limit of 200,000 splits guarantees an exact result through 20 campaigns. For larger sets the algorithm returns a feasible amount and an upper bound. Equal bounds prove optimality. A suggestion creates no reservation.

**Capacity.** All accounting uses integer cents. At every event the server enforces the following relationship.

```text
remaining = limit − reserved − uncertain − confirmed
remaining ≥ 0
```

| Recorded action | Effect on capacity |
| --- | --- |
| Reserve | Hold the full amount for ten minutes. An account and campaign pair with a reserved, uncertain or confirmed amount cannot reserve again. |
| Cancel or expire | Return an unused reservation to available capacity. Expiry is calculated from the server clock when the ledger is read or replayed. |
| Begin launch | Move reserved cents to uncertain before the buyer acts outside SantaShield. No advertising API is called. |
| Confirm | Move uncertain cents to confirmed. The amount continues to count against the cap. |
| Record that launch failed | Release the uncertain amount after the buyer checks the platform and records a reference. |

Only unused holds time out. An uncertain launch survives the ten-minute deadline, a new CSV and later revocation. Once the buyer starts a handoff, only a recorded outcome can settle it.

**Concurrent requests.** On a storage version conflict the API reads fresh state and reevaluates the same release request, up to seven retries within its retry window. A matching retry of an accepted request ID has no additional effect. The server rejects reuse of the same ID with different terms. A timeout can occur after a successful write, so refresh before taking another action.

The [three-account example](https://santashield.vercel.app/scenario) builds [six sequential snapshots](../site/lib/release-drill.ts) in an isolated, in-memory workspace. It exercises a denied reservation and a duplicate request. The platform response and buyer reference are fictional. The [pilot guide](pilot.md) explains how to test the same decisions with a team.

## Verify a release

The workspace records the limit once and allows up to 100 reservations, for at most 301 events including handoffs and resolutions. Each accepted event has an index, request ID, server timestamp and the previous hash. The hash is SHA-256 over the canonical event without its own hash field. The first event points to 64 zeroes. Each reservation records the approved scope, comparison ID, source digest and decision and check times.

The [signer](../site/lib/release-proof.ts) replays the server-built ledger before signing its canonical payload with Ed25519. A separate HKDF-SHA256 context derives the issuer key from `SANTA_SESSION_SECRET`. All workspaces under the same issuer share that public key. The signed workspace hash distinguishes their histories.

Choose **Shared limit → Signed audit**. The downloaded JSON contains `payload`, `public_key` and `signature`. Its payload uses the `santashield-release-v1` format. Keep the file private because it contains campaign IDs, names, amounts and handoff references. Keep the original CSV and decision records separately.

### In the browser

1. Open [the audit verifier](https://santashield.vercel.app/verify) on a deployment you trust. It requires no workspace access code. Expand **Signing key** and confirm the issuer key with the operator through a separate authenticated channel. The [public key endpoint](https://santashield.vercel.app/workspace/public-key) exposes this deployment’s current key. You can enter a previously trusted key for a historical audit or another issuer.
2. Select the current audit and optionally an earlier verified audit for the same workspace. Each JSON file is limited to 4 MiB. The [browser verifier](../site/lib/verify-audit.ts) reads both locally. It sends neither file to the server.
3. Choose **Verify audit**. Web Crypto checks each Ed25519 signature against the chosen public key. The [replay code](../site/lib/release-replay.ts) checks every transition and recomputes balances. With two audits it also checks that the workspace matches, timestamps advance or stay equal, the entire older event sequence is preserved and any new events occur at or after the earlier snapshot.
4. For an audit with reservations, the [result view](../site/app/verify/Verify.tsx) can hash an original CSV of up to 512 KiB on the device. It counts reservations whose signed source digest matches the exact file bytes. This check cannot establish where that file came from.

**Try a fictional example** uses a [separate disposable key](../site/lib/release-drill.ts) and a synthetic Juniper ledger. **Change one cent** alters the reported balance without re-signing the file. The signature check fails. The example key has no authority over customer records.

The page and its default key come from the same deployment. Confirming a key independently protects against accepting a replacement key inside a file. It cannot establish the integrity of the JavaScript delivered by that deployment. Finance can run its own trusted build or use the separate Python implementation.

### Independently with Python

From a trusted checkout, run the [offline verifier](../scripts/verify_release.py) with `PINNED_KEY` set to the independently confirmed 64-character lowercase hex public key. These commands assume files in Downloads. Substitute their actual paths. Use the second command when you have an independently retained `prior.json` for the same workspace.

```bash
uv run --python 3.14 --frozen --no-env-file python -m scripts.verify_release \
  "$HOME/Downloads/release.json" --public-key "$PINNED_KEY"

uv run --python 3.14 --frozen --no-env-file python -m scripts.verify_release \
  "$HOME/Downloads/release.json" --public-key "$PINNED_KEY" --previous "$HOME/Downloads/prior.json"
```

Python independently checks the signature, event sequence, hash links, eligibility times, duplicate requests and every intermediate balance. It expires unused holds at the snapshot time and compares all four totals. `--previous` checks continuity. Use `--tip` to check an independently recorded final hash.

A successful replay establishes what the issuer recorded at a particular time. The audit omits the original CSV and cannot prove its origin, an approver’s identity, the platform outcome or the absence of a more recent snapshot. Protect the issuer secret and keep prior audits with finance. Anyone who controls that secret can sign records.

## Publisher and settlement simulator

The reviewer signs a specific ad. The publisher stores a version that can change. The exchange records orders that took effect. SantaShield compares these records before activation and again when reconciling simulated spend.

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

The signed creative file checker has no upload step. The publisher and budget race share a signed sample approval but run separately. Activating the simulator places no orders.

The [launcher](../preview/serve.py) binds an ephemeral API port before starting Next.js. It passes the port and a new random bridge token to that process. The [bridge](../site/lib/bridge.ts) forwards only named resources and actions, using its own headers and the original request bytes. FastAPI checks the token and rejects ambiguous JSON, including duplicate fields. No vault field reference comes from the browser.

## Grok Bot connector

The [browser walkthrough](https://santashield.vercel.app/grok) and a [connected Grok Bot](grok-bot.md) call the same public [Streamable HTTP endpoint](../site/app/mcp/route.ts). Each client can discover two read-only tools. Only a named scenario can select the data. An agent cannot supply an approval, a URL, a workspace code or an instruction to spend.

```mermaid
flowchart LR
    bot["Grok Bot"] -->|Remote HTTPS| mcp["POST /mcp"]
    web["Browser walkthrough"] -->|Same origin| mcp
    mcp -->|check_gift_order| order["Compare six checkout fields"]
    mcp -->|check_campaign_budget| ad["Parse sample CSV and reconcile in memory"]
    order --> result["BLOCKED or MATCH · Field differences"]
    ad --> result
```

The [transport](../site/lib/mcp.ts) limits each request to 16 KiB and rejects foreign browser origins. Only the hosted `/mcp` endpoint accepts POSTs from remote clients that omit browser origin and site headers. The [tools](../site/lib/grok-tools.ts) use fixed fictional inputs, return the decision in text and structured form and always report `executed: false`. No session, provider key, persistent register or signing service participates. A real checkout would still need an independently trusted approval and enforcement at the payment provider.

## Hosted review on Vercel

On the hosted site, [`/`](../site/app/page.tsx) and [`/login`](../site/app/login/page.tsx) show the landing page even when a reviewer is signed in. The [personal agent example](../site/components/PersonalAgent.tsx) flags a changed payment account on a fictional $500 order for 100 toys. The [comparison](../site/lib/personal.ts) runs entirely in the browser with no API calls or payments.

The [hosted example](https://santashield.vercel.app/) runs the [Next.js reviewer](../site/lib/hosted.ts) with a fictional campaign. The deployed bundle contains the signed example, browser assets and a recorded race. It has no route to the desktop signing service. Only use fictional text when editing the hosted campaign. Edits travel to the server.

1. **Open a session.** Starting the campaign demo issues a time-limited, signed, host-bound cookie for a guest reviewer and opens [`/review`](../site/app/review/page.tsx). Visiting this route without a session returns the visitor to `/login`. The [`/operator` page](../site/app/operator/page.tsx) separately enforces the operator role before presenting the [receipt verifier](../site/lib/receipts.ts). Receipt files and the public keys supplied for verification stay in the browser.
2. **Read the campaign.** The server verifies the sample approval, both file hashes and the settings. It creates the changed budget and returns an AES-256-GCM encrypted snapshot bound to the campaign and session. The [browser](../site/lib/browser-session.ts) keeps that snapshot, revision and expiry in local storage.
3. **Save in a second tab.** The review and publisher tabs use `/review#review=…` and `/review#judge=…`. Web Locks serialize edits in the same browser profile. A storage event wakes the review tab. The server authenticates the supplied snapshot, compares the revision and computes the next decision. The review link alone cannot move a session to another device.
4. **Export a proof.** The server signs the ordered history with a per-session Ed25519 key. The witness key and snapshot key use separate derivations. Save the witness public key with your verification records before signing out.

Authentication detects changes to the encrypted snapshot. A user who saved an older valid snapshot can still restore it or create another branch of history. The publisher simulator has no durable latest-revision registry. A hosted sign-in grants no vault access. The buyer workspace uses its own cookie and [server-side history](#campaign-budget-workspaces).

### Prepare a deployment

From the checkout, stage an isolated directory with the [deployment builder](../scripts/stage_vercel.py). It copies only reviewed Next.js source paths and fixed public assets. It checks the approval against the bundled files, runs the budget race in a temporary directory and verifies each signed snapshot before writing the example.

```bash
uv run --python 3.14 --frozen python -m scripts.stage_vercel
```

Use the printed directory as the Vercel project root and configure these server-side values in the deployment environment. Keep the original checkout, `.env`, vault references, desktop databases and signing secrets private.

| Setting | Purpose |
| --- | --- |
| `SANTA_HOSTED=1` | Selects the hosted application at build time and runtime. |
| `SANTA_SESSION_SECRET` | A stable, high-entropy secret of at least 32 characters. Generate it once per environment. Workspace decryption depends on this value. |
| `BLOB_READ_WRITE_TOKEN` or `BLOB_STORE_ID` with OIDC | Connect a private Vercel Blob store for the buyer workspace. Keep test and production stores separate. Without storage, workspace requests fail instead of saving temporary records. |
| `SANTA_OPERATOR_HASH` | Optional lowercase SHA-256 hex digest of a separately generated, high-entropy operator access code. Omit to disable code access. |
| `WORKOS_CLIENT_ID`, `WORKOS_API_KEY`, `WORKOS_REDIRECT_URI` | Optional WorkOS sign-in. Register the exact callback `https://your-host/auth/callback` and set the redirect URI to the same address. |
| `SANTA_OPERATOR_EMAILS` | Comma-separated list of verified WorkOS addresses eligible for the operator role. Other accepted WorkOS sign-ins receive reviewer access. |

**Protect the encryption key across deployments.** Replacing `SANTA_SESSION_SECRET` changes the release issuer key, invalidates reviewer sessions and makes existing encrypted workspace records unreadable. Retain trusted historical public keys with the corresponding audits. Keep a protected recovery copy of the secret and plan a tested migration using the old key before rotation. No automatic migration is included. The `SANTA_REGISTER_DIR` filesystem backend is for isolated loopback tests only. The store rejects it on Vercel.

The simulator’s [login handlers](../site/lib/auth.ts) use a one-hour cookie with `Secure`, `HttpOnly` and `SameSite=Strict`. Signing out clears the simulator session in that browser. It leaves any WorkOS provider session separate. A shared operator code grants a role to anyone holding that code. Use individual identities when attribution matters. WorkOS was exercised with mocked responses. The demo has no connected WorkOS tenant.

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

## Verification for personal agents

Suppose an agent buys one gift and the checkout times out. The merchant could have accepted the order just before the connection broke. A second attempt could buy two gifts. At this point the user needs answers to three different questions.

| Question | Evidence to check | When evidence is missing |
| --- | --- | --- |
| What did I authorize? | A trusted record of the merchant, item, quantity, total including fees, currency, one-time or recurring terms, destination and deadline | Keep the task in draft. Ask the user to decide the missing terms. |
| What will the tool submit? | The final cart or API request, read back after discounts, defaults and other edits | Show the changed fields. Recheck the final revision after confirmation and stop if it changed again. |
| What happened? | The merchant’s order status and receipt for the original request, checked against the authorized terms | Mark the outcome unknown. Keep the amount reserved and tell the user which fact still needs checking. |

### Where the checks belong

At a handoff between agents, pass a reference to the original approval. The receiving tool should retrieve it from a trusted store, verify who issued it, check that it still applies to this user and this action, and enforce any expiry or revocation. A summary written by the requesting agent can omit the very restriction that matters.

1. **Keep the user’s instructions separate from incoming content.** A seller’s email can supply a tracking number. It cannot grant permission to change the delivery address. Keep the original approval outside the message and compare the proposed action in code. The [workshop](../santashield/agent.py) discards a blocked message and rechecks the order from its own [manifest](../santashield/workshop.py).
2. **Check the exact action immediately before execution.** Give the user the final details when asking for confirmation. [OpenAI’s computer-use guidance](https://developers.openai.com/api/docs/guides/tools-computer-use-integration#handle-user-confirmation-and-consent) calls for confirmation at the point of a financial transaction. The [desktop simulator](../preview/engine.py) checks the saved revision again after signing. A real integration needs the provider to reject a stale revision or the user to review the final action directly.
3. **Give one authorized action a stable identity.** Save the request ID and approved terms before sending. If a provider supports retries, follow its documented rules for equivalent parameters and key retention. [Stripe’s idempotency guide](https://docs.stripe.com/api/idempotent_requests) gives one example. Without a provider guarantee, check order history or ask the merchant before resubmitting. A local receipt alone cannot prevent a second purchase at the store.
4. **Verify the result independently.** Read the provider’s record using the original order ID. A signature under a trusted key establishes the integrity of the signed fields. The current order status, delivery and any later changes need their own evidence. Store only the identifiers and evidence needed for follow-up. Keep account credentials and private documents out of receipts.

### What you can reproduce here

Run the [offline evaluation](../scripts/evaluate.py) from the repository root.

```bash
uv run --python 3.14 --frozen --no-env-file python -m scripts.evaluate
```

In the permissive condition the simulated analyst marked every request safe. Across 36 altered orders and one over-limit order, the signer received **zero calls**. All four clean controls were released. With the analyst offline, all four clean controls were held. This illustrates the cost of requiring a successful check during an outage. The [test assertions](../tests/test_evaluate.py) cover fixed examples and do not estimate real-world fraud detection.

The [concurrent workshop test](../tests/test_app.py) also submits the same approved shipment six times in one session and requires one signature and one stored receipt. The [desktop exchange](../preview/exchange.py) demonstrates duplicate handling at the receiving end. The [hosted walkthrough](https://santashield.vercel.app/scenario) shows why an unresolved handoff still consumes budget. These examples do not connect to a personal inbox, merchant checkout or payment processor.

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

The [workspace API tests](../site/tests/register-api.test.mjs) use an isolated encrypted store. When six individually approved campaigns competed for two reservations, two writes succeeded. Eight identical requests shared a single reservation. The [allocation tests](../site/tests/allocate.test.mjs) compare the planner against independent exhaustive search on 2,048 small cases and all 1,048,576 subsets of a 20-campaign case. In one synthetic 100-campaign case, 50 campaigns fit and the selected amount was three cents below the known optimum. The planner returned an upper bound and marked that result unproven.

```bash
uv sync --python 3.14 --frozen
uv run --python 3.14 pytest -n auto -q
uv run --python 3.14 python -m scripts.preview_drill
uv run --python 3.14 python -m scripts.campaign_drill
uv run --python 3.14 python -m scripts.budget_drill
```

The drills write `publisher-drill.md`, `campaign-drill.md` and `budget-drill.md` under `artifacts/`. The recorded 18-process run submitted 256 distinct $39 bids twice. The ledger accepted 128 and denied 128. Reconciliation identified a $39 gap after a worker exited. Recovery left 128 receipts totaling $4,992, with $8 remaining. Process scheduling and timing vary by host.

The [CI workflow](../.github/workflows/verify.yml) also builds, lints and type-checks the site. Parallel Node tests exercise workspace access, CSV parsing, allocation, releases, signatures and encrypted storage. The [receipt check](../scripts/check_receipts.py) generates valid and altered Python records and verifies the decisions in Web Crypto.

```bash
(cd site && npm ci && npm run build && npm run lint && npm run typecheck)
(cd site && node --experimental-strip-types --test \
  --test-concurrency="$(node -p 'require("node:os").availableParallelism()')" tests/*.test.mjs)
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

The [workspace check](../scripts/check_workspace.py) uses separate buyer and guest profiles with fictional budgets. The [release check](../scripts/check_releases.py) exercises the shared limit and verifies the downloaded audit. It then loads the anonymous verifier and blocks network access before selecting files. These checks require loopback and an explicit port. The final [CI step](../.github/workflows/verify.yml) builds a temporary hosted stage and runs all three browser checks in parallel. It uses an isolated directory for encrypted records and has no live ad account.
