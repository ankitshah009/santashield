'use client'

import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { Config } from './types'
import { Icon, post, download } from './ui'

const buyers = [
  ['Prospecting', 'scan-eye'],
  ['Retargeting', 'route'],
  ['Gift guide', 'gift'],
  ['Last call', 'timer'],
] as const
const agents = [...buyers, ['Late request', 'lock-keyhole']] as const
const next = { ready: 'run', interrupted: 'recover', recovered: 'revoke', revoked: 'run' } as const
const expected = { run: 'interrupted', recover: 'recovered', revoke: 'revoked' } as const
const progress = {
  run: 'Starting four buying processes…',
  recover: 'Looking up the original receipt…',
  revoke: 'Testing a new $1 request…',
  seal: 'Requesting the 1Password signing key…',
}
const amount = new Intl.NumberFormat('en-US')
const money = (cents: number) => '$' + amount.format(cents / 100)
const signature = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{128}$/.test(value)

type Order = {
  agent: string
  cents: number
  status: 'queued' | 'denied' | 'leased' | 'reserved' | 'committed'
  attempts: number
  reason: string
}

type Snapshot = {
  phase: keyof typeof next
  cap_cents: number
  committed_cents: number
  reserved_cents: number
  available_cents: number
  delivered_cents: number
  receipts: number
  processes: number
  revoked: boolean
  orders: Order[]
  reconciliation?: { status: 'pending' | 'balanced' }
}

// Keep the original signed objects intact. The UI only needs a subset of their fields.
type Audit = Snapshot & {
  phase: Exclude<Snapshot['phase'], 'ready'>
  pool: string
  signature: string
}
type Closeout = { kind: string; audit: Audit; public_key: string; signature: string }

const initial: Snapshot = {
  phase: 'ready',
  cap_cents: 500_000,
  committed_cents: 0,
  reserved_cents: 0,
  available_cents: 500_000,
  delivered_cents: 0,
  receipts: 0,
  processes: buyers.length,
  revoked: false,
  orders: buyers.map(([agent]) => ({
    agent,
    cents: 200_000,
    status: 'queued',
    attempts: 0,
    reason: '',
  })),
}

function Meter({ state }: { state: Snapshot }) {
  const { cap_cents: cap, committed_cents: paid, reserved_cents: held } = state
  const used = paid + held
  return (
    <section className="ledger" aria-label="Shared spending limit">
      <div className="figures">
        <div>
          <span>Budget in use</span>
          <strong id="race-used">
            {money(used)} <small>of {money(cap)}</small>
          </strong>
        </div>
        <div className="exchange">
          <span>
            <Icon name="receipt" />
            Exchange
          </span>
          <b id="race-delivery">
            {money(state.delivered_cents)} · {state.receipts} receipts
          </b>
          <small id="race-balance" hidden={!state.reconciliation}>
            {state.reconciliation?.status === 'balanced'
              ? 'Balanced'
              : money(state.delivered_cents - paid) + ' to reconcile'}
          </small>
        </div>
      </div>
      <div
        className="meter"
        role="meter"
        aria-label="Committed and held"
        aria-valuemin={0}
        aria-valuemax={cap / 100}
        aria-valuenow={used / 100}
        aria-valuetext={money(used) + ' of ' + money(cap)}
      >
        <div className="paid" style={{ width: (100 * paid) / cap + '%' }} />
        <div className="held" style={{ width: (100 * held) / cap + '%' }} />
      </div>
      <dl className="balance">
        <div>
          <dt>Committed</dt>
          <dd id="race-paid">{money(paid)}</dd>
        </div>
        <div>
          <dt>Held</dt>
          <dd id="race-held">{money(held)}</dd>
        </div>
        <div>
          <dt id="race-remaining">{state.revoked ? 'Locked' : 'Available'}</dt>
          <dd id="race-free">{money(state.available_cents)}</dd>
        </div>
      </dl>
    </section>
  )
}

function badge(order: Order): [string, string] {
  switch (order.status) {
    case 'denied':
      return ['denied', order.reason === 'revoked' ? 'Revoked' : 'Denied']
    case 'reserved':
    case 'leased':
      return ['held', 'Held']
    case 'committed':
      return ['paid', order.attempts > 1 ? 'Recovered' : 'Committed']
    case 'queued':
      return ['queued', 'Ready']
  }
}

function Orders({ state }: { state: Snapshot }) {
  const byAgent = new Map(state.orders.map((order) => [order.agent, order] as const))
  return (
    <section>
      <div className="column-head">
        <h3>Buying agents</h3>
        <span id="race-workers">{state.processes} processes</span>
      </div>
      <ul id="race-orders">
        {agents.map(([name, symbol]) => {
          const order = byAgent.get(name)
          if (!order) return null
          const [kind, caption] = badge(order)
          return (
            <li key={name} data-kind={kind}>
              <span className="agent">
                <Icon name={symbol} />
                {name}
              </span>
              <span className="amount">{money(order.cents)}</span>
              <b>{caption}</b>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Timeline({ state }: { state: Snapshot }) {
  const interrupted = state.phase === 'interrupted'
  const affected = state.orders.find(
    (o) => o.status === 'leased' || o.status === 'reserved' || o.attempts > 1,
  )
  const who = buyers.find(([name]) => name === affected?.agent)?.[0] ?? 'One buyer'
  const steps: [string, string, string][] =
    state.phase === 'ready'
      ? [
          [
            'route',
            'Four bids at once',
            'Each process asks for $2,000. Together they want $8,000.',
          ],
          ['shield', 'One shared limit', 'Only two requests fit under the signed $5,000 cap.'],
          ['timer', 'A worker will crash', 'Can you retry a missing receipt without paying twice?'],
        ]
      : [
          ['check', 'Two accepted, two denied', 'The last two bids would each exceed the limit.'],
          interrupted
            ? [
                'triangle-alert',
                who + ' lost its receipt',
                'The exchange filled the order. The worker crashed before it could confirm.',
              ]
            : [
                'check',
                'No duplicate charge',
                who + ' retried with the same request ID and got the original receipt.',
              ],
          interrupted
            ? ['undo-2', 'Recover the order', 'Retry after the old worker’s lease expires.']
            : state.revoked
              ? [
                  'lock',
                  'New $1 request denied',
                  'Revocation locked the remaining ' + money(state.available_cents) + '.',
                ]
              : [
                  'lock',
                  'Test the remaining budget',
                  'Revoke approval, then let a buyer try to spend $1.',
                ],
        ]
  return (
    <section>
      <div className="column-head">
        <h3>What happens</h3>
      </div>
      <ol id="race-log">
        {steps.map(([symbol, title, detail]) => (
          <li key={title} data-step={symbol}>
            <span>
              <Icon name={symbol} />
            </span>
            <div>
              <b>{title}</b>
              <p>{detail}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

function summary(state: Snapshot, closeout: Closeout | null) {
  if (closeout) {
    const key = closeout.public_key
    return 'Sealed with 1Password key ' + key.slice(0, 8) + '…' + key.slice(-8) + '.'
  }
  switch (state.phase) {
    case 'ready':
      return 'Four buyers will compete for one budget.'
    case 'interrupted':
      return money(state.reserved_cents) + ' stays on hold until the receipt is confirmed.'
    case 'recovered':
      return (
        'Retry complete. Still ' +
        state.receipts +
        ' receipts for ' +
        money(state.delivered_cents) +
        '.'
      )
    case 'revoked':
      return 'Approval revoked. No new spending allowed.'
  }
}

export default function Budget({ config }: { config: Config | null }) {
  const panel = useRef<HTMLDialogElement>(null)
  const primary = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [audit, setAudit] = useState<Audit | null>(null)
  const [closeout, setCloseout] = useState<Closeout | null>(null)
  const [pending, setPending] = useState<keyof typeof progress | null>(null)
  const [failure, setFailure] = useState<'race' | 'seal' | null>(null)
  const state = audit ?? initial
  const action = next[state.phase]
  const busy = pending !== null
  const canSeal = config?.sealing === true && audit?.phase === 'revoked'

  useEffect(() => {
    if (open && !panel.current?.open) panel.current?.showModal()
  }, [open])

  useEffect(() => {
    if (!panel.current?.open) return
    panel.current.scrollTop = 0
    primary.current?.focus({ preventScroll: true })
  }, [audit])

  function reset() {
    setAudit(null)
    setCloseout(null)
    setFailure(null)
  }

  async function advance() {
    if (busy) return
    setPending(action)
    setFailure(null)
    try {
      const body = action === 'run' ? { action } : { action, pool: audit?.pool }
      const result = await post<Audit>('race', body)
      if (
        result.phase !== expected[action] ||
        !result.pool ||
        (action !== 'run' && result.pool !== audit?.pool) ||
        !Array.isArray(result.orders) ||
        !signature(result.signature)
      )
        throw new Error()
      setAudit(result)
      setCloseout(null)
    } catch {
      setFailure('race')
    } finally {
      setPending(null)
    }
  }

  async function seal() {
    if (!canSeal || !audit || busy) return
    if (closeout) return download(closeout, 'SantaShield-closeout.json')
    setPending('seal')
    setFailure(null)
    try {
      // The server owns the audited records. Only its handle and witness signature go back.
      const signed = await post<Closeout>('seal', { pool: audit.pool, signature: audit.signature })
      if (
        signed.kind !== 'santashield-closeout-v1' ||
        signed.audit?.pool !== audit.pool ||
        signed.audit.phase !== 'revoked' ||
        signed.audit.signature !== audit.signature ||
        typeof signed.public_key !== 'string' ||
        !/^[a-f0-9]{64}$/.test(signed.public_key) ||
        !signature(signed.signature)
      )
        throw new Error()
      setCloseout(signed)
      download(signed, 'SantaShield-closeout.json')
    } catch {
      setFailure('seal')
    } finally {
      setPending(null)
    }
  }

  const message = pending
    ? config?.hosted
      ? 'Loading the next signed snapshot…'
      : progress[pending]
    : failure === 'seal'
      ? 'No 1Password seal. You can still export the original audit.'
      : failure === 'race'
        ? 'Could not confirm this step. Try again.'
        : summary(state, closeout)

  return (
    <>
      <button
        id="race"
        type="button"
        className="light"
        aria-haspopup="dialog"
        aria-controls="race-panel"
        onClick={() => setOpen(true)}
      >
        <Icon name="route" />
        Shared budget
      </button>
      {open
        ? createPortal(
            <dialog
              id="race-panel"
              ref={panel}
              aria-labelledby="race-title"
              data-phase={state.phase}
              aria-busy={busy && pending !== 'seal'}
              data-seal={canSeal ? (closeout ? 'signed' : 'available') : undefined}
              onClose={() => setOpen(false)}
              onClick={(event) => {
                const dialog = event.currentTarget
                if (event.target !== dialog) return
                const { left, right, top, bottom } = dialog.getBoundingClientRect()
                const { clientX: x, clientY: y } = event
                if (x < left || x > right || y < top || y > bottom) dialog.close()
              }}
            >
              <div className="sheet-head">
                <h2 id="race-title">Shared budget</h2>
                <span className="sandbox">
                  <Icon name="flask-conical" />
                  {config?.hosted ? 'Recorded drill · No real spend' : 'Simulation · No real spend'}
                </span>
                <button
                  id="race-export"
                  type="button"
                  hidden={!audit}
                  disabled={busy}
                  onClick={() =>
                    audit && download(audit, 'SantaShield-' + audit.phase + '-audit.json')
                  }
                >
                  <Icon name="down" />
                  Export audit
                </button>
                <button
                  type="button"
                  className="x"
                  aria-label="Close"
                  onClick={() => panel.current?.close()}
                >
                  <Icon name="cross" />
                </button>
              </div>
              <div className="board">
                <Meter state={state} />
                <div className="split">
                  <Orders state={state} />
                  <Timeline state={state} />
                </div>
              </div>
              <div className="race-foot">
                <p
                  id="race-status"
                  role="status"
                  aria-atomic="true"
                  className={failure ? 'error' : undefined}
                >
                  {message}
                </p>
                <button
                  id="race-reset"
                  type="button"
                  hidden={failure !== 'race' || !audit}
                  onClick={reset}
                >
                  Start over
                </button>
                <button
                  id="race-seal"
                  type="button"
                  className="light"
                  hidden={!canSeal}
                  aria-busy={pending === 'seal'}
                  disabled={busy}
                  onClick={seal}
                  title={closeout ? 'Public key: ' + closeout.public_key : undefined}
                >
                  <Icon name={closeout ? 'down' : 'key'} />
                  {closeout ? 'Download closeout' : 'Seal with 1Password'}
                </button>
                <button
                  id="race-run"
                  type="button"
                  className="main-action"
                  hidden={action !== 'run'}
                  ref={action === 'run' ? primary : null}
                  disabled={busy}
                  onClick={advance}
                >
                  {state.revoked ? (
                    <>
                      <Icon name="reset" />
                      Run again
                    </>
                  ) : (
                    <>
                      {config?.hosted ? 'Replay race' : 'Start race'}
                      <Icon name="arrow" />
                    </>
                  )}
                </button>
                <button
                  id="race-recover"
                  type="button"
                  className="main-action"
                  hidden={action !== 'recover'}
                  ref={action === 'recover' ? primary : null}
                  disabled={busy}
                  onClick={advance}
                >
                  <Icon name="undo-2" />
                  Retry safely
                </button>
                <button
                  id="race-revoke"
                  type="button"
                  className="main-action"
                  hidden={action !== 'revoke'}
                  ref={action === 'revoke' ? primary : null}
                  disabled={busy}
                  onClick={advance}
                >
                  <Icon name="lock" />
                  Revoke approval
                </button>
              </div>
            </dialog>,
            document.body,
          )
        : null}
    </>
  )
}
