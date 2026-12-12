'use client'
import Link from 'next/link'
import { useMemo, useRef, useState, type FormEvent } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  CircleAlert,
  CircleCheck,
  Clock3,
  Download,
  FileCheck2,
  Globe2,
  Hourglass,
  LockKeyhole,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react'
import { allocate } from '../../lib/allocate'
import type { Workspace, Campaign, Action } from '../../lib/register-types'
import type { ReleaseAction, ReleaseView, Reservation, SignedAudit } from '../../lib/release-types'
import { amount, Busy, ErrorLine, field, Frame, Sheet, stamp } from './Controls'
import s from './workspace.module.css'
import r from './releases.module.css'

export type ReleaseControls = {
  act: (a: Action) => Promise<boolean>
  busy: boolean
  error: string
  clear: () => void
}
type WithoutId<T> = T extends unknown ? Omit<T, 'requestId'> : never
type Send = (command: WithoutId<ReleaseAction>) => Promise<boolean>
type Prompt = { kind: 'dispatch' | 'cancel' | 'resolve'; hold: Reservation }
const clientKey = (name: string) => name.normalize('NFC').trim().replace(/\s+/gu, ' ')
const completed = new Set(['expired', 'cancelled', 'failed'])
const shortStatus = {
  expired: 'Expired',
  cancelled: 'Cancelled',
  failed: 'Not launched',
  uncertain: 'Awaiting result',
  reserved: 'On hold',
  confirmed: 'Confirmed',
}

export function saveAudit(audit: SignedAudit) {
  const blob = new Blob([JSON.stringify(audit, null, 2) + '\n'], { type: 'application/json' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = 'santashield-release-' + new Date().toISOString().slice(0, 10) + '.json'
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}

function SetLimit({ workspace, send, busy }: { workspace: Workspace; send: Send; busy: boolean }) {
  const lifetime = workspace.campaigns.filter(
    (c) => c.basis === 'lifetime' && ['pending', 'approved'].includes(c.status),
  )
  const clients = [...new Set(lifetime.map((c) => clientKey(c.client)))]
  const [chosen, setChosen] = useState('')
  const [message, setMessage] = useState('')
  const client = clients.includes(chosen) ? chosen : (clients[0] ?? '')
  const currencies = [
    ...new Set(lifetime.filter((c) => clientKey(c.client) === client).map((c) => c.currency)),
  ]
  function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const value = field(form, 'limit')
    const [whole, part = ''] = value.split('.')
    const limitCents = Number(whole + part.padEnd(2, '0'))
    if (!/^\d+(?:\.\d{1,2})?$/.test(value) || !Number.isSafeInteger(limitCents) || limitCents < 1) {
      setMessage('Enter a positive limit with up to two decimal places.')
      return
    }
    setMessage('')
    void send({ action: 'setLimit', client, currency: field(form, 'currency'), limitCents })
  }
  return (
    <section className={r.setup}>
      <div className={s.stack}>
        <div className={r.icon}>
          <ShieldCheck />
        </div>
        <h2>One budget across ad accounts</h2>
        <p>
          Each campaign can match its approval and still put the client over budget. Set the total
          from the media plan, then reserve funds before each launch.
        </p>
        <Link prefetch={false} className="link" href="/scenario">
          See a $5,000 example <ArrowUpRight />
        </Link>
      </div>
      {client ? (
        <form className={s.stack} onSubmit={create}>
          <label>
            Client
            <select
              id="limit-client"
              required
              value={client}
              onChange={(e) => setChosen(e.target.value)}
            >
              {clients.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          <div className={r.inputs}>
            <label>
              Lifetime limit
              <input
                required
                name="limit"
                id="limit-amount"
                inputMode="decimal"
                autoComplete="off"
                placeholder="5000.00"
                maxLength={19}
              />
            </label>
            <label>
              Currency
              <select name="currency" id="limit-currency" key={client} required>
                {currencies.map((currency) => (
                  <option key={currency}>{currency}</option>
                ))}
              </select>
            </label>
          </div>
          <small>
            This workspace gets one permanent client, currency and limit. A new budget needs a
            separate workspace.
          </small>
          <ErrorLine text={message} />
          <button className="main-action" disabled={busy} id="set-limit">
            <LockKeyhole />
            <Busy active={busy}>Set shared limit</Busy>
          </button>
        </form>
      ) : (
        <div className={r.hint}>
          <h3>Start with a lifetime budget</h3>
          <p>
            Choose Request approval above and select Lifetime as the period. Daily budgets stay
            separate because they have no fixed total.
          </p>
        </div>
      )}
    </section>
  )
}

export function Balances({
  book,
  demo = false,
  snapshot = false,
}: {
  book: ReleaseView
  demo?: boolean
  snapshot?: boolean
}) {
  const { policy, remainingCents, confirmedCents, reservedCents, uncertainCents } = book
  const money = (cents: number) => amount({ currency: policy.currency, cents })
  const parts = [
    { label: 'Confirmed', cents: confirmedCents, shade: 'committed' },
    { label: 'On hold', cents: reservedCents, shade: 'held' },
    { label: 'Awaiting result', cents: uncertainCents, shade: 'pending' },
    { label: 'Available', cents: remainingCents, shade: 'free' },
  ]
  return (
    <section className={r.balance} aria-label="Shared lifetime limit">
      <div className={s.line}>
        <div>
          <div className={r.overline}>
            {snapshot
              ? 'Available at time of audit'
              : demo
                ? 'Available to reserve'
                : policy.client + ' · Available to reserve'}
          </div>
          <div className={r.total} id="release-remaining" aria-live="polite">
            {money(remainingCents)}
          </div>
        </div>
        <div className={r.ceiling}>
          Lifetime limit<strong>{money(policy.limitCents)}</strong>
        </div>
      </div>
      <div className={r.track} aria-hidden>
        {parts.map((part) => (
          <div
            key={part.shade}
            data-money={part.shade}
            style={{ width: (part.cents / policy.limitCents) * 100 + '%' }}
          />
        ))}
      </div>
      <dl className={r.legend}>
        {parts.map((part) => (
          <div key={part.shade}>
            <dt>
              <i data-money={part.shade} />
              {part.label}
            </dt>
            <dd>{money(part.cents)}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function Confirm({
  prompt,
  book,
  close,
  send,
  controls,
}: {
  prompt: Prompt
  book: ReleaseView
  close: () => void
  send: Send
  controls: ReleaseControls
}) {
  const { hold, kind } = prompt
  const { busy, error } = controls
  const money = (cents: number) => amount({ cents, currency: book.policy.currency })
  const active = book.reservations.find((item) => item.id === hold.id)
  const stale = active?.status !== hold.status
  const blocked = kind === 'dispatch' && book.blocked[hold.campaignId]
  const [reference, setReference] = useState('')
  async function decide(outcome?: 'confirmed' | 'failed') {
    const reservationId = hold.id
    const done =
      kind === 'resolve'
        ? outcome &&
          (await send({ action: 'settle', reservationId, outcome, reference: reference.trim() }))
        : await send({ action: kind, reservationId })
    if (done) close()
  }
  return (
    <Sheet
      title={
        {
          dispatch: 'Ready for manual launch?',
          cancel: 'Cancel this hold?',
          resolve: 'What happened in the ad platform?',
        }[kind]
      }
      close={close}
      busy={busy}
    >
      <div className={s.stack}>
        <div className={s.summary}>
          <div className={s.cap}>{book.policy.client}</div>
          <h2>{hold.name}</h2>
          <dl className={s.details}>
            <dt>Ad account</dt>
            <dd>{hold.accountId}</dd>
            <dt>Campaign ID</dt>
            <dd>{hold.platformCampaignId}</dd>
            <dt>Lifetime budget</dt>
            <dd>{money(hold.cents)}</dd>
          </dl>
        </div>
        {stale || blocked ? (
          <ErrorLine
            text={stale ? 'This hold changed. Close and check the latest status.' : blocked || ''}
          />
        ) : (
          <>
            {kind === 'resolve' ? (
              <>
                <p>
                  Check the platform’s activity log. Only mark “Not launched” if you verified the
                  launch failed. If the result is unclear, close this window and keep the budget
                  reserved.
                </p>
                <label>
                  Platform reference
                  <input
                    id="platform-ref"
                    value={reference}
                    onChange={(e) => setReference(e.target.value)}
                    autoComplete="off"
                    required
                    maxLength={160}
                    placeholder="Activity log or support ticket ID"
                  />
                </label>
                <small>
                  The outcome and reference are your report. SantaShield cannot check the platform
                  for you. A confirmed launch permanently counts toward this limit.
                </small>
              </>
            ) : kind === 'dispatch' ? (
              <p>
                Record the handoff before launching in the ad platform. Once recorded,{' '}
                {money(hold.cents)} stays unavailable until someone verifies the outcome.
                SantaShield does not run the ad.
              </p>
            ) : (
              <p>
                Only cancel if no one has started this launch. This returns {money(hold.cents)} to
                the shared budget.
              </p>
            )}
            <ErrorLine text={error} />
            <div className={s.buttons}>
              {kind === 'resolve' ? (
                <>
                  <button
                    className="light"
                    disabled={busy || !reference.trim()}
                    id="settle-failed"
                    onClick={() => void decide('failed')}
                  >
                    Not launched
                  </button>
                  <button
                    className="main-action"
                    disabled={busy || !reference.trim()}
                    id="settle-confirmed"
                    onClick={() => void decide('confirmed')}
                  >
                    Confirmed
                  </button>
                </>
              ) : (
                <>
                  <button className="light" disabled={busy} onClick={close}>
                    Go back
                  </button>
                  <button
                    className="main-action"
                    disabled={busy}
                    id={'confirm-' + kind}
                    onClick={() => void decide()}
                  >
                    <Busy active={busy}>
                      {kind === 'dispatch' ? 'Record handoff' : 'Cancel hold'}
                    </Busy>
                  </button>
                </>
              )}
            </div>
          </>
        )}
      </div>
    </Sheet>
  )
}

function Planner({ plans, book }: { plans: Campaign[]; book: ReleaseView }) {
  const [selected, setSelected] = useState('')
  const feasible = plans.filter((p) => p.cents <= book.remainingCents)
  const priority = feasible.some((c) => c.id === selected) ? selected : undefined
  const result = useMemo(
    () => allocate(plans, book.remainingCents, priority),
    [plans, book.remainingCents, priority],
  )
  const money = (cents: number) => amount({ cents, currency: book.policy.currency })
  if (!result.ids.length || plans.length < 2) return null
  return (
    <section className={r.planner} aria-label="Campaign planner">
      <div aria-live="polite">
        <h3>
          {result.ids.length} of {plans.length} eligible campaigns fit · {money(result.cents)}
        </h3>
        <p>
          {result.ids.map((id) => plans.find((c) => c.id === id)!.name).join(' + ')} ·{' '}
          {money(book.remainingCents - result.cents)} left
        </p>
        <small>
          Maximizes campaign count{priority ? ' with your priority included' : ''}, then{' '}
          {result.optimal
            ? 'uses the most budget.'
            : 'estimates the best use of the budget. Up to ' +
              money(result.upperCents - result.cents) +
              ' more may fit.'}{' '}
          Reserve each campaign separately.
        </small>
      </div>
      <label>
        Prioritize
        <select
          id="release-priority"
          value={priority ?? ''}
          onChange={(e) => setSelected(e.target.value)}
        >
          <option value="">No preference</option>
          {feasible.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} · {c.campaignId}
            </option>
          ))}
        </select>
      </label>
    </section>
  )
}

type Operations = { busy: boolean; send: Send; open: (prompt: Prompt) => void }
function Campaigns({
  workspace,
  book,
  operations,
}: {
  workspace: Workspace
  book: ReleaseView
  operations?: Operations
}) {
  const demo = !operations
  const rows = workspace.campaigns.filter(
    (c) =>
      clientKey(c.client) === book.policy.client &&
      c.currency === book.policy.currency &&
      c.basis === 'lifetime',
  )
  const eligible = useMemo(
    () => workspace.campaigns.filter((c) => book.eligible.includes(c.id)),
    [workspace.campaigns, book.eligible],
  )
  return (
    <>
      {operations && <Planner plans={eligible} book={book} />}
      <section className={r.list} aria-label="Launch decisions">
        <div className={r.listHead}>
          <h3>{demo ? 'Campaigns' : 'Lifetime campaigns'}</h3>
          <small>
            {demo ? (
              <>
                <FileCheck2 /> 3 approvals match the CSV
              </>
            ) : (
              'Holds expire after 10 minutes'
            )}
          </small>
        </div>
        {rows.map((c, i) => {
          const hold = book.reservations.find((h) => h.campaignId === c.id)
          const active = hold && !completed.has(hold.status) ? hold : undefined
          const blocked = book.blocked[c.id]
          const short = c.cents > book.remainingCents
          const ready = book.eligible.includes(c.id)
          const canReserve = ready && !short
          const state =
            active?.status ??
            (demo && hold?.status === 'failed'
              ? 'failed'
              : canReserve
                ? 'ready'
                : ready
                  ? 'over'
                  : 'blocked')
          const status =
            state === 'ready'
              ? 'Ready'
              : state === 'over'
                ? 'Over limit'
                : state === 'blocked'
                  ? 'Needs review'
                  : shortStatus[state]
          const StateIcon =
            state === 'ready' || state === 'confirmed'
              ? CircleCheck
              : state === 'reserved'
                ? Clock3
                : state === 'uncertain'
                  ? Hourglass
                  : CircleAlert
          const reason =
            active?.status === 'uncertain'
              ? 'Check the ad platform before freeing funds.'
              : active?.status === 'confirmed'
                ? active.reference
                : active?.status === 'reserved'
                  ? blocked || (!demo ? 'Held until ' + stamp(active.expiresAt) : '')
                  : state === 'failed'
                    ? hold?.reference
                    : blocked ||
                      (short
                        ? amount({ currency: c.currency, cents: c.cents - book.remainingCents }) +
                          ' short'
                        : '')
          return (
            <div key={c.id} className={r.row} data-stage={state}>
              <div className={r.name}>
                {demo && (
                  <span className={r.city} data-city={i}>
                    {c.name.slice(0, 2).toUpperCase()}
                  </span>
                )}
                <div>
                  <b>{c.name}</b>
                  <small>
                    Account {c.accountId}
                    {!demo && ' · ID ' + c.campaignId}
                  </small>
                </div>
              </div>
              <b>{amount(c)}</b>
              <div className={r.decision}>
                <strong>
                  <StateIcon />
                  {status}
                </strong>
                {reason && <small>{reason}</small>}
              </div>
              {operations && (
                <div className={r.actions}>
                  {active?.status === 'reserved' ? (
                    <>
                      <button
                        className="link"
                        id={'cancel-' + active.id}
                        disabled={operations.busy}
                        onClick={() => operations.open({ kind: 'cancel', hold: active })}
                      >
                        Cancel hold
                      </button>
                      {!blocked && (
                        <button
                          className="light"
                          id={'dispatch-' + active.id}
                          disabled={operations.busy}
                          onClick={() => operations.open({ kind: 'dispatch', hold: active })}
                        >
                          Begin launch
                        </button>
                      )}
                    </>
                  ) : active?.status === 'uncertain' ? (
                    <button
                      className="main-action"
                      id={'resolve-' + active.id}
                      disabled={operations.busy}
                      onClick={() => operations.open({ kind: 'resolve', hold: active })}
                    >
                      Resolve
                    </button>
                  ) : (
                    canReserve && (
                      <button
                        className="light"
                        id={'reserve-' + c.id}
                        disabled={operations.busy}
                        onClick={() =>
                          void operations.send({
                            action: 'reserve',
                            campaignId: c.id,
                            checkId: workspace.checks[0].id,
                          })
                        }
                      >
                        Reserve
                      </button>
                    )
                  )}
                </div>
              )}
            </div>
          )
        })}
      </section>
    </>
  )
}

export default function Releases({
  workspace,
  controls,
}: {
  workspace: Workspace
  controls: ReleaseControls
}) {
  const { act, busy, clear } = controls
  const [prompt, setPrompt] = useState<Prompt>()
  const pending = useRef(new Map<string, string>())
  const book = workspace.releases
  async function send(command: WithoutId<ReleaseAction>) {
    // Reuse the same intent after a lost acknowledgement, even if another action ran in between.
    const key = JSON.stringify(command)
    const requestId = pending.current.get(key) ?? crypto.randomUUID().replaceAll('-', '')
    pending.current.set(key, requestId)
    const success = await act({ ...command, requestId })
    if (success) pending.current.delete(key)
    return success
  }
  if (!book) return <SetLimit workspace={workspace} send={send} busy={busy} />
  const history = book.reservations.filter((h) => completed.has(h.status))
  return (
    <div className={r.release}>
      <Balances book={book} />
      <div className={s.line}>
        <span className={s.minor}>
          Requires a matching CSV checked in the last 15 minutes. Outcomes are recorded manually.
        </span>
        <button
          className="light"
          id="download-audit"
          disabled={busy}
          onClick={() => void act({ action: 'audit' })}
        >
          <Download /> Signed audit
        </button>
      </div>
      <Campaigns
        workspace={workspace}
        book={book}
        operations={{
          busy,
          send,
          open: (p) => {
            clear()
            setPrompt(p)
          },
        }}
      />
      {!!history.length && (
        <details className={r.past}>
          <summary>Returned to budget ({history.length})</summary>
          {history.map((hold) => (
            <div className={s.line} key={hold.id}>
              <b>
                {hold.name} · {amount({ currency: book.policy.currency, cents: hold.cents })}
              </b>
              <span>
                {shortStatus[hold.status]} · {stamp(hold.resolvedAt ?? hold.expiresAt)}
                {hold.reference && ' · ' + hold.reference}
              </span>
            </div>
          ))}
        </details>
      )}
      <div className={s.line}>
        <small>
          {book.eventCount} signed audit {book.eventCount === 1 ? 'entry' : 'entries'} on export ·
          Latest hash {book.tip.slice(0, 12)}…
        </small>
        <Link className="link" href="/verify" prefetch={false}>
          Verify an audit <ArrowUpRight />
        </Link>
      </div>
      {prompt && (
        <Confirm
          prompt={prompt}
          book={book}
          close={() => {
            setPrompt(undefined)
            clear()
          }}
          send={send}
          controls={controls}
        />
      )}
    </div>
  )
}

const steps = [
  'Check approvals',
  'Reserve two budgets',
  'Try a third launch',
  'Retry the request',
  'Resolve Lisbon',
  'Reserve Sedona',
]
export function Scenario({
  stages,
}: {
  stages: { title: string; body: string; workspace: Workspace }[]
}) {
  const [index, setIndex] = useState(0)
  const { title, body, workspace } = stages[index]
  const book = workspace.releases!
  const last = index === stages.length - 1
  return (
    <Frame
      bar={
        <Link className="main-action" href="/workspace" prefetch={false}>
          Open workspace <ArrowRight />
        </Link>
      }
    >
      <main className={s.main + ' ' + r.demo}>
        <div className={r.context}>
          <span className={r.logo}>
            <Globe2 />
          </span>
          <div>
            <div className={r.overline}>Paid media · Interactive example</div>
            <h1>Juniper Travel</h1>
          </div>
        </div>
        <div className={r.drill}>
          <section className={r.story} aria-label="Example controls">
            <div aria-live="polite" aria-atomic>
              <div className={r.stepcount}>
                Step {index + 1} of {stages.length}
              </div>
              <h2>{title}</h2>
              <p>{body}</p>
            </div>
            <div className={r.stepButtons}>
              <button
                className="light"
                id="previous-step"
                aria-label="Previous step"
                disabled={!index}
                onClick={() => setIndex(index - 1)}
              >
                <ArrowLeft />
              </button>
              <button
                className="main-action"
                id="next-step"
                onClick={() => setIndex(last ? 0 : index + 1)}
              >
                {last ? (
                  <>
                    <RotateCcw /> Start over
                  </>
                ) : (
                  <>
                    {steps[index + 1]} <ArrowRight />
                  </>
                )}
              </button>
            </div>
            <nav aria-label="Walkthrough steps" className={r.progress}>
              {steps.map((name, i) => (
                <button
                  key={name}
                  aria-current={index === i ? 'step' : undefined}
                  data-done={i < index}
                  onClick={() => setIndex(i)}
                >
                  <span>{i < index ? <Check /> : i + 1}</span>
                  {name}
                </button>
              ))}
            </nav>
          </section>
          <div className={r.release}>
            <Balances book={book} demo />
            <Campaigns book={book} workspace={workspace} />
            <div className={s.line}>
              <div className={r.note}>
                <ShieldCheck />
                <span>
                  {book.eventCount} {book.eventCount === 1 ? 'event' : 'events'} recorded ·{' '}
                  {index === 3
                    ? 'Same request, unchanged history'
                    : 'Latest hash ' + book.tip.slice(0, 12) + '…'}
                </span>
              </div>
              <Link className="link" href="/verify" prefetch={false}>
                Check a sample audit <ArrowUpRight />
              </Link>
            </div>
          </div>
        </div>
        <p className={r.disclaimer}>
          Fictional data. This walkthrough runs the workspace rules in sequence. No campaigns are
          launched.
        </p>
      </main>
    </Frame>
  )
}
