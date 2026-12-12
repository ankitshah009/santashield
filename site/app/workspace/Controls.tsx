'use client'
import Link from 'next/link'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ArrowRight, Check, CheckCircle2, Copy, LoaderCircle, X } from 'lucide-react'
import { Brand } from '../../components/Desk'
import {
  currencies,
  type Action,
  type Approval,
  type BudgetRow,
  type Campaign,
  type Guest,
  type Plan,
  type Reply,
} from '../../lib/register-types'
import s from './workspace.module.css'

export class Issue extends Error {
  status: number
  constructor(text: string, status: number) {
    super(text)
    this.status = status
  }
}
export async function api(body: Action, workspaceId?: string): Promise<Reply> {
  try {
    const response = await fetch('/workspace/api', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      headers: {
        'content-type': 'application/json',
        'x-santashield': 'workspace',
        ...(workspaceId ? { 'x-santashield-workspace': workspaceId } : {}),
      },
      signal: AbortSignal.timeout(20000),
      body: JSON.stringify(body),
    })
    const data: Reply = await response.json()
    if (!response.ok)
      throw new Issue(data.error || 'Unable to process this request.', response.status)
    return data
  } catch (error) {
    if (error instanceof Issue) throw error
    throw new Issue(
      'Could not confirm the result. Check your connection and refresh before trying again.',
      0,
    )
  }
}
export function amount(row: Pick<BudgetRow, 'currency' | 'cents'>) {
  const n = String(Math.abs(row.cents)).padStart(3, '0')
  const fraction = n.slice(-2)
  const value = Number(n.slice(0, -2)).toLocaleString('en-US')
  return (
    (row.cents < 0 ? '−' : '') +
    row.currency +
    ' ' +
    value +
    (fraction === '00' ? '' : '.' + fraction)
  )
}
export function stamp(iso: string) {
  return (
    new Date(iso).toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZone: 'UTC',
    }) + ' UTC'
  )
}
export function day(date: string) {
  return new Date(date + 'T00:00:00Z').toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}
export function field(form: FormData, name: string) {
  return String(form.get(name) ?? '').trim()
}
export function Frame({ children, bar }: { children: ReactNode; bar?: ReactNode }) {
  return (
    <div className={s.shell}>
      <header className={s.head}>
        <div className={s.bar}>
          <Link href="/" prefetch={false} aria-label="SantaShield home" className={s.logo}>
            <Brand />
          </Link>
          {bar}
        </div>
      </header>
      {children}
    </div>
  )
}
export function ErrorLine({ text }: { text?: string }) {
  return text ? (
    <div className={s.error} role="alert">
      {text}
    </div>
  ) : null
}
export function Busy({ active, children }: { active: boolean; children: ReactNode }) {
  return (
    <>
      {active && <LoaderCircle className="spin" aria-hidden />}
      {children}
    </>
  )
}
export function Sheet({
  title,
  children,
  close,
  wide,
  busy,
  closeId,
}: {
  title: string
  children: ReactNode
  close?: () => void
  wide?: boolean
  busy?: boolean
  closeId?: string
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    return () => el.close()
  }, [])
  return (
    <dialog
      className={wide ? s.wide : s.sheet}
      ref={dialog}
      aria-labelledby="sheet-title"
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close?.()
      }}
    >
      <div className={s.sheetHead}>
        <h2 id="sheet-title">{title}</h2>
        {close && (
          <button
            id={closeId}
            type="button"
            className="x"
            disabled={busy}
            onClick={close}
            aria-label="Close"
          >
            <X />
          </button>
        )}
      </div>
      {children}
    </dialog>
  )
}
export function CopyValue({ text, id, label }: { text: string; id: string; label: string }) {
  const input = useRef<HTMLInputElement>(null)
  const [status, setStatus] = useState('')
  async function copy() {
    input.current?.select()
    try {
      await navigator.clipboard.writeText(text)
      setStatus('Copied')
    } catch {
      setStatus('Select and copy the text manually.')
    }
  }
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      <div className={s.copy}>
        <input
          id={id}
          ref={input}
          onFocus={(event) => event.target.select()}
          value={text}
          spellCheck={false}
          readOnly
        />
        <button type="button" className="light" onClick={copy}>
          {status === 'Copied' ? <Check /> : <Copy />}
          {status === 'Copied' ? 'Copied' : 'Copy'}
        </button>
      </div>
      {status && status !== 'Copied' && <small role="status">{status}</small>}
    </div>
  )
}

export function Summary({ campaign: c }: { campaign: Campaign }) {
  return (
    <div className={s.summary}>
      <div className={s.cap}>{c.client}</div>
      <h2>{c.name}</h2>
      <div className={s.money}>
        {amount(c)} <span>{c.basis === 'daily' ? 'per day' : 'lifetime'}</span>
      </div>
      <dl className={s.details}>
        <dt>Ad account ID</dt>
        <dd>{c.accountId}</dd>
        <dt>Campaign ID</dt>
        <dd>{c.campaignId}</dd>
        <dt>Valid through</dt>
        <dd>{day(c.validThrough)} UTC</dd>
      </dl>
    </div>
  )
}
export function CurrencyOptions() {
  return currencies.map((x) => (
    <option key={x} value={x}>
      {x}
    </option>
  ))
}

export function RequestForm({
  add,
  busy,
  error,
  prefill,
}: {
  add: (plan: Plan) => void
  busy: boolean
  error: string
  prefill?: Partial<Plan>
}) {
  const [message, setMessage] = useState('')
  const today = new Date().toISOString().slice(0, 10)
  function request(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const value = field(form, 'amount')
    const [whole, part = ''] = value.split('.')
    const cents = Number(whole + part.padEnd(2, '0'))
    if (!/^\d+(?:\.\d{1,2})?$/.test(value) || !Number.isSafeInteger(cents) || cents < 1) {
      setMessage('Enter a positive amount with up to two decimal places, such as 5000.00.')
      return
    }
    setMessage('')
    add({
      client: field(form, 'client'),
      name: field(form, 'name'),
      accountId: field(form, 'accountId'),
      campaignId: field(form, 'campaignId'),
      currency: field(form, 'currency'),
      basis: field(form, 'basis') as Plan['basis'],
      cents,
      validThrough: field(form, 'validThrough'),
    })
  }
  return (
    <form onSubmit={request} className={s.stack}>
      <p>Use the client’s media plan for the budget and the draft ad for both IDs.</p>
      <label>
        Client
        <input
          autoComplete="off"
          name="client"
          maxLength={100}
          required
          defaultValue={prefill?.client}
        />
      </label>
      <label>
        Campaign name
        <input
          autoComplete="off"
          name="name"
          maxLength={200}
          required
          defaultValue={prefill?.name}
        />
      </label>
      <div className={s.pair}>
        <label>
          Ad account ID
          <input
            autoComplete="off"
            name="accountId"
            required
            maxLength={48}
            defaultValue={prefill?.accountId}
          />
        </label>
        <label>
          Campaign ID
          <input
            autoComplete="off"
            name="campaignId"
            inputMode="numeric"
            maxLength={40}
            required
            defaultValue={prefill?.campaignId}
          />
        </label>
      </div>
      <div className={s.triple}>
        <label>
          Budget
          <input
            autoComplete="off"
            name="amount"
            placeholder="0.00"
            inputMode="decimal"
            required
            maxLength={19}
          />
        </label>
        <label>
          Currency
          <select name="currency" defaultValue={prefill?.currency ?? 'USD'} required>
            <CurrencyOptions />
          </select>
        </label>
        <label>
          Period
          <select name="basis" defaultValue={prefill?.basis ?? ''} required>
            <option value="" disabled>
              Choose
            </option>
            <option value="daily">Daily</option>
            <option value="lifetime">Lifetime</option>
          </select>
        </label>
      </div>
      <label>
        Valid through (UTC)
        <input type="date" name="validThrough" min={today} required />
      </label>
      <ErrorLine text={message || error} />
      <button disabled={busy} className="main-action" id="request-link">
        <Busy active={busy}>Create approval link</Busy>
        <ArrowRight />
      </button>
      <small>Share the link yourself. SantaShield won’t send a message or change your ads.</small>
    </form>
  )
}

export function Review() {
  const invite = useRef<Guest | null>(null)
  const [approval, setApproval] = useState<Approval>()
  const [done, setDone] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!invite.current) {
      const [workspaceId, id, token, ...rest] = window.location.hash.slice(1).split('.')
      window.history.replaceState(null, '', window.location.pathname)
      if (!workspaceId || !id || !token || rest.length) {
        Promise.resolve().then(() =>
          setError('Open the full link from the person who requested this review.'),
        )
        return
      }
      invite.current = { workspaceId, id, token }
    }
    let active = true
    api({ action: 'preview', ...invite.current })
      .then((r) => {
        if (active) setApproval(r.approval)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [])
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!invite.current || busy) return
    const choice = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null)?.value
    if (choice !== 'approved' && choice !== 'declined') return
    const form = new FormData(e.currentTarget)
    setError('')
    setBusy(true)
    try {
      await api({
        action: 'decide',
        ...invite.current,
        decision: { result: choice, by: field(form, 'by'), note: field(form, 'note') },
      })
      invite.current = null
      setDone(choice)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Frame bar={<span className={s.minor}>Client review</span>}>
      <main className={s.solo}>
        {approval ? (
          <>
            <div className={s.sectionTitle}>
              <h1>Review budget</h1>
              <p>Requested by {approval.workspace}</p>
            </div>
            <div className={s.review}>
              <Summary campaign={approval.campaign} />
              {done ? (
                <div id="decision-recorded" className={s.stack} role="status">
                  <CheckCircle2 className={s.successIcon} />
                  <h2>Budget {done}</h2>
                  <p>
                    {approval.workspace} can now see your decision. This link has been used. No ad
                    settings changed.
                  </p>
                </div>
              ) : (
                <form onSubmit={submit} className={s.stack}>
                  <h2>Your decision</h2>
                  <p>
                    Approve only if the account, campaign, amount and period match the media plan.
                  </p>
                  <label>
                    Your name
                    <input
                      id="reviewer-name"
                      name="by"
                      autoComplete="name"
                      maxLength={100}
                      required
                    />
                  </label>
                  <label>
                    Note to the buyer (optional)
                    <textarea id="reviewer-note" name="note" rows={3} maxLength={500} />
                  </label>
                  <ErrorLine text={error} />
                  <div className={s.buttons}>
                    <button className="light" disabled={busy} value="declined" id="decline-budget">
                      Decline
                    </button>
                    <button
                      className="main-action"
                      disabled={busy}
                      value="approved"
                      id="approve-budget"
                    >
                      <Busy active={busy}>Approve budget</Busy>
                    </button>
                  </div>
                  <small>
                    Your name and decision will be saved with this request. This one-use link
                    expires {stamp(approval.campaign.linkExpiresAt)}. No ads will run from this
                    action.
                  </small>
                </form>
              )}
            </div>
          </>
        ) : error ? (
          <div className={s.sectionTitle}>
            <h1>Review unavailable</h1>
            <p role="alert">{error}</p>
          </div>
        ) : (
          <p role="status">Opening your request…</p>
        )}
      </main>
    </Frame>
  )
}
