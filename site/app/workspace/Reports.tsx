'use client'

import { useMemo, useRef, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  CircleCheck,
  CircleAlert,
  Download,
  FileJson,
  FileSpreadsheet,
} from 'lucide-react'
import { BudgetImportError, budgetTemplate, parseBudgets } from '../../lib/budget-import'
import { checkCsv, proofJson } from '../../lib/check-export'
import type { Action, BudgetRow, Check, CheckRow } from '../../lib/register-types'
import { amount, Busy, CurrencyOptions, day, ErrorLine, stamp } from './Controls'
import s from './workspace.module.css'

type CompareProps = {
  busy: boolean
  error: string
  run: (input: Extract<Action, { action: 'compare' }>) => void
}

function download(filename: string, content: string) {
  const type = filename.endsWith('.csv') ? 'text/csv' : 'application/json'
  const file = new Blob([content], { type: type + ';charset=utf-8' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(file)
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
}

const period = (row: BudgetRow) => (row.basis === 'daily' ? 'per day' : 'lifetime')

export function Compare({ busy, error, run }: CompareProps) {
  const revision = useRef(0)
  const [upload, setUpload] = useState<{ csv: string; bytes: number } | null>(null)
  const [reading, setReading] = useState(false)
  const [problem, setProblem] = useState('')
  const [accountId, setAccountId] = useState('')
  const [currency, setCurrency] = useState('')

  async function select(file?: File) {
    const current = ++revision.current
    setUpload(null)
    // A replacement file may belong to another client. Do not reuse its
    // predecessor's defaults. Values entered before the first pick are valid.
    if (current > 1) {
      setAccountId('')
      setCurrency('')
    }
    setProblem('')
    setReading(false)
    if (!file) return
    if (!file.size || file.size > 512 * 1024) {
      setProblem('Choose a nonempty CSV no larger than 512 KiB.')
      return
    }
    setReading(true)
    try {
      const bytes = await file.arrayBuffer()
      // Keep the UTF-8 BOM and line endings so the server hashes the exact input.
      const csv = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
      if (current === revision.current) setUpload({ csv, bytes: file.size })
    } catch {
      if (current === revision.current)
        setProblem('Could not read this file. Save it as a UTF-8 CSV and try again.')
    } finally {
      if (current === revision.current) setReading(false)
    }
  }

  const preview = useMemo(() => {
    if (!upload) return null
    try {
      return { rows: parseBudgets(upload.csv, { accountId, currency }) }
    } catch (err) {
      return {
        error:
          err instanceof BudgetImportError ? err.message : 'Check the CSV format and try again.',
      }
    }
  }, [upload, accountId, currency])
  const rows = preview?.rows

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!upload || !rows?.length || busy || reading) return
    run({
      action: 'compare',
      csv: upload.csv,
      ...(accountId.trim() && { accountId: accountId.trim() }),
      ...(currency && { currency }),
    })
  }

  return (
    <form className={s.stack} onSubmit={submit}>
      <div className={s.line}>
        <p>
          Use one row per campaign with its account ID, campaign ID, name, currency and daily or
          lifetime budget.
        </p>
        <button
          className="link"
          type="button"
          id="download-template"
          onClick={() => download('campaign-budgets.csv', '\uFEFF' + budgetTemplate)}
        >
          <Download aria-hidden />
          Download CSV template
        </button>
      </div>
      <label className={s.fileBox}>
        Campaign export
        <input
          type="file"
          id="budget-file"
          disabled={busy}
          required
          accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values"
          onChange={(e) => select(e.currentTarget.files?.[0])}
        />
        <small>UTF-8 · Up to 200 campaigns · 512 KiB max</small>
      </label>
      <details>
        <summary>Missing the account ID or currency column?</summary>
        <p className={s.minor}>
          These values apply to the entire file only when the corresponding column is missing.
        </p>
        <div className={s.pair}>
          <label>
            Account ID
            <input
              name="accountId"
              autoComplete="off"
              maxLength={48}
              value={accountId}
              disabled={busy}
              onChange={(e) => setAccountId(e.target.value)}
              placeholder="Single account"
            />
          </label>
          <label>
            Currency
            <select
              name="currency"
              value={currency}
              disabled={busy}
              onChange={(e) => setCurrency(e.target.value)}
            >
              <option value="">Use file</option>
              <CurrencyOptions />
            </select>
          </label>
        </div>
      </details>
      {reading && (
        <p role="status" className={s.minor}>
          Reading export…
        </p>
      )}
      {upload && rows && (
        <section className={s.preview} aria-label="Preview before upload">
          <div className={s.line} role="status">
            <strong>
              {rows.length} {rows.length === 1 ? 'campaign' : 'campaigns'}
            </strong>
            <small>{upload.bytes.toLocaleString('en-US')} bytes · Preview on device</small>
          </div>
          {rows.slice(0, 3).map((row) => (
            <div className={s.budgetLine} key={row.accountId + ':' + row.campaignId}>
              <div>
                <strong>{row.name}</strong>
                <p className={s.minor}>
                  Account {row.accountId} · Campaign {row.campaignId}
                </p>
              </div>
              <div>
                <strong>{amount(row)}</strong>
                <p className={s.minor}>{period(row)}</p>
              </div>
            </div>
          ))}
          {rows.length > 3 && (
            <small>Showing the first 3. All {rows.length} campaigns will be checked.</small>
          )}
        </section>
      )}
      <ErrorLine text={problem || preview?.error || error} />
      <p className={s.minor}>
        Comparing sends the full CSV to your workspace and saves the comparison. Remove unrelated
        columns first. Your ads stay unchanged.
      </p>
      <button
        type="submit"
        className="main-action"
        id="run-comparison"
        disabled={busy || reading || !rows?.length}
      >
        <Busy active={busy}>{busy ? 'Comparing…' : 'Compare budgets'}</Busy>
        <ArrowRight aria-hidden />
      </button>
    </form>
  )
}

function Figure({ label, row }: { label: string; row: BudgetRow | null }) {
  return (
    <div>
      <p className={s.cap}>{label}</p>
      {row ? (
        <>
          <strong>{amount(row)}</strong> <span className={s.minor}>{period(row)}</span>
        </>
      ) : (
        <span className={s.minor}>Missing</span>
      )}
    </div>
  )
}

function difference({ plan, actual, reasons }: CheckRow) {
  if (
    !plan ||
    !actual ||
    plan.accountId !== actual.accountId ||
    plan.campaignId !== actual.campaignId ||
    plan.currency !== actual.currency ||
    plan.basis !== actual.basis ||
    reasons.includes('Duplicate campaign in export') ||
    reasons.includes('Conflicting account currencies')
  )
    return ''
  const delta = actual.cents - plan.cents
  if (!delta) return ''
  return (
    amount({ currency: plan.currency, cents: Math.abs(delta) }) +
    (delta > 0 ? ' above plan' : ' below plan') +
    (plan.basis === 'daily' ? ' per day' : '')
  )
}

type RequestApproval = (row: BudgetRow) => void

function Finding({ row, request }: { row: CheckRow; request: RequestApproval }) {
  const { plan, actual, reasons } = row
  const campaign = actual ?? plan
  const decision = plan?.decision
  const delta = difference(row)
  return (
    <article className={s.finding} data-review={!!reasons.length}>
      <div className={s.line}>
        <div>
          {plan && <p className={s.cap}>{plan.client}</p>}
          <h3>{campaign?.name ?? 'Unknown campaign'}</h3>
        </div>
        <strong>{reasons.length ? reasons.join(' · ') : 'Matched'}</strong>
      </div>
      <div className={s.pair}>
        <Figure label="Plan" row={plan} />
        <Figure label="Export" row={actual} />
      </div>
      {delta && <strong>{delta}</strong>}
      {decision && (
        <p className={s.minor}>
          {decision.result === 'approved' ? 'Approved' : 'Declined'} · {decision.by} (self-reported)
          · {stamp(decision.at)}
        </p>
      )}
      <details>
        <summary>Campaign and approval details</summary>
        <dl className={s.details}>
          <dt>Ad account ID</dt>
          <dd>{campaign?.accountId}</dd>
          <dt>Campaign ID</dt>
          <dd>{campaign?.campaignId}</dd>
          {plan && actual && plan.name !== actual.name && (
            <>
              <dt>Plan name</dt>
              <dd>{plan.name}</dd>
            </>
          )}
          {plan && (
            <>
              <dt>Plan status</dt>
              <dd>{plan.status}</dd>
              <dt>Valid through</dt>
              <dd>{day(plan.validThrough)} UTC</dd>
              {decision?.note && (
                <>
                  <dt>Reviewer note</dt>
                  <dd>{decision.note}</dd>
                </>
              )}
              {plan.revokedAt && (
                <>
                  <dt>Revoked</dt>
                  <dd>{stamp(plan.revokedAt)}</dd>
                </>
              )}
            </>
          )}
        </dl>
      </details>
      {campaign && (!plan || ['expired', 'declined', 'revoked'].includes(plan.status)) && (
        <button type="button" className="link" onClick={() => request(campaign)}>
          Request approval
          <ArrowRight aria-hidden />
        </button>
      )}
    </article>
  )
}

export function Report({
  check,
  name,
  request,
}: {
  check: Check
  name: string
  request: RequestApproval
}) {
  const changes = check.rows.filter((r) => r.reasons.length)
  const matched = check.rows.filter((r) => !r.reasons.length)
  const filename = 'budget-check-' + check.at.slice(0, 10) + '-' + check.id.slice(0, 8)
  return (
    <div className={s.stack}>
      <div id="check-result" className={changes.length ? s.error : s.good} role="status">
        {changes.length ? <CircleAlert aria-hidden /> : <CircleCheck aria-hidden />}
        <strong>{changes.length ? 'Needs review' : 'All matched'}</strong>
        <span>
          {changes.length
            ? changes.length + ' of ' + check.rows.length + ' flagged'
            : matched.length + (matched.length === 1 ? ' campaign' : ' campaigns')}
        </span>
      </div>
      <p className={s.minor}>
        {name} · {stamp(check.at)}. This report reflects the approval status at the time of
        comparison.
      </p>
      <div className={s.buttons}>
        <button
          type="button"
          id="export-csv"
          className="main-action"
          onClick={() => download(filename + '.csv', checkCsv(check))}
        >
          <FileSpreadsheet aria-hidden />
          Export CSV
        </button>
        <button
          type="button"
          id="export-json"
          className="light"
          onClick={() => download(filename + '.json', proofJson(check, name))}
        >
          <FileJson aria-hidden />
          Export JSON
        </button>
      </div>
      <details>
        <summary>Source CSV fingerprint</summary>
        <p className={s.minor}>The SHA-256 digest covers the uploaded bytes.</p>
        <code className={s.digest}>{check.digest}</code>
      </details>
      {[...changes, ...matched].map((row, index) => (
        <Finding key={check.id + ':' + index} row={row} request={request} />
      ))}
    </div>
  )
}
