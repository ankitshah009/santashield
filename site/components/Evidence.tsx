'use client'

import { useEffect, useRef, useState } from 'react'
import { checkBundle } from '../lib/proof'
import type { Campaign, CampaignEvent, Config, Field } from './types'
import { Icon, post, download, fields, names, money, fmt, stamp } from './ui'

const titles = {
  history: 'Launch history',
  proof: 'Verify the evidence',
  scope: 'What changed?',
  signature: 'Signed approval',
  about: 'How SantaShield works',
}

type Props = {
  config: Config
  state: Campaign
  view: keyof typeof titles
  onClose: () => void
}

type Bundle = {
  payload: Pick<Campaign, 'revision' | 'publisher_id' | 'status'> & {
    event_count: number
    chain_tip: string
  }
  events: { event: CampaignEvent }[]
}

function Key({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd className="key">{value}</dd>
    </>
  )
}

function Scope({ state }: Pick<Props, 'state'>) {
  return (
    <>
      <p>Revision {state.revision} · A single changed field keeps the simulator paused.</p>
      <table className="sheet-table">
        <thead>
          <tr>
            <th>Field</th>
            <th>Approved</th>
            <th>Publisher</th>
          </tr>
        </thead>
        <tbody>
          {(Object.keys(fields) as Field[]).map((key) => (
            <tr
              key={key}
              className={state.current[key] !== state.approved[key] ? 'changed' : undefined}
            >
              <td>{fields[key]}</td>
              <td>{fmt(key, state.approved[key])}</td>
              <td>{fmt(key, state.current[key])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

function Signature({ state, config }: Pick<Props, 'state' | 'config'>) {
  return (
    <>
      <p>
        The sample Aubric verdict is Ship. The media owner supplied the budget, destination and
        account. The signature protects this original approval even when the publisher changes.
      </p>
      <dl className="keys">
        <Key label="Evaluation" value={state.approved.evaluation_id} />
        <Key
          label="Signed at"
          value={new Date(state.manifest.payload.signed_at).toLocaleString()}
        />
        <Key label="Approval public key" value={config.approval_key} />
        <Key label="Ed25519 signature" value={state.manifest.signature} />
        {state.activation && (
          <Key label="Activation operator public key" value={state.activation.public_key} />
        )}
      </dl>
      <details>
        <summary>Witness and auditor public keys</summary>
        <dl className="keys">
          <Key label="Publisher witness" value={config.witness_key} />
          <Key label="Budget auditor" value={config.audit_key} />
        </dl>
      </details>
      <small>
        Share public keys through a separate trusted channel. Confirm each key with its owner before
        verifying a receipt. The sample approval key cannot establish a real customer’s identity.
      </small>
    </>
  )
}

function History({ state }: Pick<Props, 'state'>) {
  return (
    <>
      <p>Publisher {state.publisher_id} · Most recent first</p>
      <ol className="history">
        {[...state.events].reverse().map((event) => (
          <li key={event.revision}>
            <div className="event-head">
              <strong>{names[event.action]}</strong>
              <small>
                R{event.revision} · {stamp(event.at)}
              </small>
            </div>
            <p>{event.detail}</p>
            {event.changes.length > 0 && (
              <details>
                <summary>
                  {event.changes.length} {event.changes.length === 1 ? 'difference' : 'differences'}
                </summary>
                {event.changes.map((change) => (
                  <span key={change.field}>
                    <strong>{fields[change.field]}</strong> · {fmt(change.field, change.approved)} →{' '}
                    {fmt(change.field, change.current)}
                  </span>
                ))}
              </details>
            )}
          </li>
        ))}
      </ol>
    </>
  )
}

function About({ config }: Pick<Props, 'config'>) {
  return (
    <>
      <ol id="about-steps">
        <li>
          <strong>Start with the signed ad.</strong> A sample Aubric evaluation recommends Ship. The
          buyer approves the exact creative, copy and seven launch settings, including a $5,000
          budget.
        </li>
        <li>
          <strong>Check what the publisher saved.</strong> The simulator stores a tenfold budget.
          SantaShield reads back the ad, compares nine fields and keeps the launch paused.
        </li>
        <li>
          <strong>Restore and confirm.</strong>{' '}
          {config.sealing
            ? 'An exact match unlocks authorization with the operator key in 1Password.'
            : 'An exact match allows one simulated activation.'}{' '}
          Try an edit in another tab and watch the decision change here.
        </li>
        <li>
          <strong>Keep the evidence.</strong> A second key signs a record of the changes. Try
          altering a copy, then check both signatures in your browser.
        </li>
        <li>
          <strong>Test the shared limit.</strong>{' '}
          {config.hosted
            ? 'Replay a signed example of four buyers competing for $5,000.'
            : 'Run four buyer processes against the same $5,000.'}{' '}
          Recover a lost receipt and revoke the remaining budget.
        </li>
      </ol>
      <p>
        {config.hosted
          ? 'This hosted review uses a fictional campaign and has no access to Grok or 1Password.'
          : config.grok
            ? 'Draft requests use live Grok credits. The campaign and ad spend are simulated.'
            : 'This rehearsal uses a fictional campaign without live provider access.'}{' '}
        Check my files verifies exports on your device.
      </p>
    </>
  )
}

async function inspect(bundle: Bundle, witness: string, approval: string, altered: boolean) {
  const copy = altered ? structuredClone(bundle) : bundle
  const digit = copy.events[0].event.changes.find((change) => change.field === 'budget_cents')
  if (!digit || typeof digit.current !== 'number') throw new Error('Missing initial budget')
  if (altered) digit.current += 100
  const valid = await checkBundle(copy, witness, approval)
  return { bundle, altered, valid, cents: digit.current }
}

function Proof({ state, config }: Pick<Props, 'state' | 'config'>) {
  const { session_id, publisher_id, revision } = state
  const { witness_key, approval_key } = config
  const request = useRef<Promise<Bundle> | null>(null)
  const [result, setResult] = useState<Awaited<ReturnType<typeof inspect>> | null>(null)
  const [checking, setChecking] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    // One request for the revision visible when the dialog opened, also in Strict Mode.
    const inflight: Promise<Bundle> =
      request.current ?? post<Bundle>('proof', { session_id, revision })
    request.current = inflight
    inflight
      .then((bundle) => {
        if (!active) return
        if (bundle.payload.publisher_id !== publisher_id || bundle.payload.revision !== revision) {
          throw new Error('Unexpected proof revision')
        }
        return inspect(bundle, witness_key, approval_key, false)
      })
      .then((verified) => {
        if (active && verified) setResult(verified)
      })
      .catch(() => {
        if (active) setFailed(true)
      })
    return () => {
      active = false
    }
  }, [session_id, publisher_id, revision, witness_key, approval_key])

  if (failed)
    return (
      <div className="proof-head" id="integrity" data-valid="no" role="alert">
        Could not verify this proof. Close this snapshot and try the latest revision.
      </div>
    )
  if (!result)
    return (
      <div className="proof-head" id="integrity" role="status">
        Checking signatures…
      </div>
    )
  const { bundle, cents, valid, altered } = result
  const p = bundle.payload
  const verdict = valid
    ? 'Two signatures verified · ' + p.event_count + (p.event_count === 1 ? ' event' : ' events')
    : altered
      ? 'Changed history rejected'
      : 'Verification unavailable or invalid'
  const explanation = valid
    ? 'Try changing $50,000 to $50,001 in a copy of the first event.'
    : altered
      ? 'The original approval is intact. Changing one digit breaks the chain of evidence.'
      : 'Check this proof in a current browser with Ed25519 support.'

  async function toggle() {
    setChecking(true)
    try {
      setResult(await inspect(bundle, witness_key, approval_key, !altered))
    } catch {
      setFailed(true)
    } finally {
      setChecking(false)
    }
  }

  return (
    <>
      <p>
        Revision {p.revision} ·{' '}
        {p.status === 'active'
          ? 'Active in simulator'
          : p.status === 'ready'
            ? 'Ready for activation'
            : 'Launch paused'}
      </p>
      <div className="proof-head" id="integrity" role="status" data-valid={valid ? 'yes' : 'no'}>
        <Icon name={valid ? 'shield-check' : 'shield-x'} />
        {verdict}
      </div>
      <p id="proof-line">{explanation}</p>
      <dl className="keys">
        <Key label="First event · saved budget" value={money(cents)} />
        <Key label="Latest SHA-256 hash" value={p.chain_tip} />
      </dl>
      <details>
        <summary>Public keys for offline verification</summary>
        <dl className="keys">
          <Key label="Approval key" value={approval_key} />
          <Key label="Witness key for this server session" value={witness_key} />
        </dl>
      </details>
      <small>
        The browser checks both signatures and the event sequence. A valid proof records what
        happened at export. It can document a paused launch.
      </small>
      <div className="buttons">
        <button
          id="mutate"
          type="button"
          className="light"
          disabled={checking || (!valid && !altered)}
          onClick={toggle}
        >
          {altered ? 'Restore digit' : 'Change one digit'}
        </button>
        <button
          className="main-action"
          id="download-proof"
          type="button"
          onClick={() =>
            download(bundle, 'SantaShield-' + publisher_id + '-R' + revision + '.json')
          }
        >
          <Icon name="down" />
          Download original
        </button>
      </div>
    </>
  )
}

export default function Evidence({ config, state, view, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [snapshot] = useState(state)
  const stale = state.session_id !== snapshot.session_id || state.revision !== snapshot.revision

  useEffect(() => {
    const el = dialog.current
    if (el && !el.open) el.showModal()
    return () => {
      el?.close()
    }
  }, [])

  return (
    <dialog
      id="sheet"
      ref={dialog}
      aria-labelledby="sheet-title"
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return
        const r = e.currentTarget.getBoundingClientRect()
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
          onClose()
      }}
    >
      <div className="sheet-head">
        <h2 id="sheet-title">{titles[view]}</h2>
        <button className="x" type="button" aria-label="Close" onClick={onClose}>
          <Icon name="cross" />
        </button>
      </div>
      <div id="content">
        <p id="snapshot-warning" role="status" hidden={!stale}>
          {stale && (
            <>The publisher changed. Close this snapshot to view revision {state.revision}.</>
          )}
        </p>
        {view === 'scope' && <Scope state={snapshot} />}
        {view === 'signature' && <Signature config={config} state={snapshot} />}
        {view === 'history' && <History state={snapshot} />}
        {view === 'proof' && <Proof config={config} state={snapshot} />}
        {view === 'about' && <About config={config} />}
      </div>
    </dialog>
  )
}
