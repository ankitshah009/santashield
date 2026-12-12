'use client'

import Link from 'next/link'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  CircleAlert,
  FileCheck2,
  FileKey2,
  Fingerprint,
  LockKeyhole,
  Printer,
  ShieldCheck,
} from 'lucide-react'
import { verifyAudit } from '../../lib/verify-audit'
import { sha256 } from '../../lib/proof'
import type { SignedAudit } from '../../lib/release-types'
import { Balances } from '../workspace/Releases'
import { Frame, amount, stamp, Busy } from '../workspace/Controls'
import s from '../workspace/workspace.module.css'
import v from './verify.module.css'

type Result = Awaited<ReturnType<typeof verifyAudit>> & {
  sample: boolean
  compared: boolean
  issuer: string
}
const label = {
  expired: 'Expired',
  reserved: 'On hold',
  cancelled: 'Cancelled',
  failed: 'Not launched',
  confirmed: 'Confirmed',
  uncertain: 'Awaiting result',
}
const limit = 4 * 1024 * 1024
const guidance =
  'https://github.com/ankitshah009/santashield/blob/main/docs/architecture.md#verify-a-release'
function SourceMatch({ result }: { result: Result }) {
  const [notice, setNotice] = useState('')
  const version = useRef(0)
  async function match(file?: File) {
    const current = ++version.current
    setNotice('')
    if (!file) return
    if (!file.size || file.size > 512 * 1024) {
      setNotice('Choose the original CSV, up to 512 KiB.')
      return
    }
    try {
      const digest = await sha256(await file.arrayBuffer())
      if (current !== version.current) return
      const matched = result.book.reservations.filter(
        (item) => result.sources[item.checkId] === digest,
      )
      setNotice(
        matched.length
          ? 'Exact file match for ' +
              matched.length +
              ' ' +
              (matched.length === 1 ? 'reservation.' : 'reservations.')
          : 'This file does not match any signed CSV digest. Check the original bytes, including line endings.',
      )
    } catch {
      if (current === version.current) setNotice('Could not read this file.')
    }
  }
  return (
    <div className={v.source}>
      <label>
        Check an original campaign CSV
        <input
          id="audit-source"
          type="file"
          accept=".csv,.tsv,text/csv"
          onChange={(e) => void match(e.currentTarget.files?.[0])}
        />
      </label>
      <small role="status">
        {notice ||
          'Compare the original file with the signed SHA-256 digests. Files stay on this device.'}
      </small>
    </div>
  )
}

function Statement({ result, tamper }: { result: Result; tamper: () => void }) {
  const { book, at, sample, issuer, compared } = result
  const open = book.reservations.filter((item) => item.status === 'uncertain').length
  return (
    <section className={v.statement} id="audit-result" aria-label="Verified audit">
      <div className={s.line}>
        <span role="status" className={sample ? v.sample : v.pass}>
          <ShieldCheck />
          {sample ? 'Fictional example · Test signature valid' : 'Signature and balances verified'}
        </span>
        <button type="button" className="link" onClick={() => window.print()}>
          <Printer /> Print summary
        </button>
      </div>
      <div>
        <h2>{book.policy.client}</h2>
        <p>
          {stamp(at)} · {result.eventCount} {result.eventCount === 1 ? 'event' : 'events'}
        </p>
      </div>
      {sample && (
        <div className={v.example}>
          <p>
            This sample uses a disposable key. See what happens if someone adds one cent to the
            available balance.
          </p>
          <button id="alter-audit" className="light" onClick={tamper}>
            Change one cent <ArrowRight />
          </button>
        </div>
      )}
      {compared && (
        <div className={v.matched}>
          <Check /> Earlier history matches this audit.
        </div>
      )}
      <Balances book={book} snapshot />
      {open > 0 && (
        <p className={v.warning}>
          <CircleAlert /> {open} {open === 1 ? 'launch still needs' : 'launches still need'} a
          platform check. That budget remains unavailable.
        </p>
      )}
      <div className={v.log}>
        <h3>Launch records</h3>
        {book.reservations.length === 0 && <p>No reservations at the time of this audit.</p>}
        {book.reservations.map((item) => (
          <details key={item.id}>
            <summary>
              <span>{item.name}</span>
              <b>{amount({ cents: item.cents, currency: book.policy.currency })}</b>
              <span>{label[item.status]}</span>
            </summary>
            <dl className={s.details}>
              <dt>Account / campaign</dt>
              <dd>
                {item.accountId} / {item.platformCampaignId}
              </dd>
              <dt>Reserved</dt>
              <dd>{stamp(item.reservedAt)}</dd>
              {item.dispatchedAt && (
                <>
                  <dt>Handoff</dt>
                  <dd>{stamp(item.dispatchedAt)}</dd>
                </>
              )}
              {item.resolvedAt && (
                <>
                  <dt>Resolved</dt>
                  <dd>{stamp(item.resolvedAt)}</dd>
                </>
              )}
              {item.reference && (
                <>
                  <dt>Reference</dt>
                  <dd>{item.reference}</dd>
                </>
              )}
              <dt>CSV SHA-256</dt>
              <dd>
                <code>{result.sources[item.checkId]}</code>
              </dd>
            </dl>
          </details>
        ))}
      </div>
      {!sample && book.reservations.length > 0 && <SourceMatch result={result} />}
      <details className={v.proof}>
        <summary>Verification details</summary>
        <dl className={s.details}>
          <dt>Ed25519 key</dt>
          <dd>
            <code>{issuer}</code>
          </dd>
          <dt>Workspace hash</dt>
          <dd>
            <code>{result.workspaceHash}</code>
          </dd>
          <dt>Last event hash</dt>
          <dd>
            <code>{result.tip}</code>
          </dd>
        </dl>
      </details>
      <small>
        The signature covers the recorded history at this time. Check the approver’s identity,
        launch outcome and actual spend with the original sources.
      </small>
    </section>
  )
}

export default function Verify({ pin, sample }: { pin: string; sample: SignedAudit }) {
  const [busy, setBusy] = useState(false)
  const [issue, setIssue] = useState('')
  const [record, setRecord] = useState<Result>()
  const [key, setKey] = useState(pin)
  const [file, setFile] = useState<File>()
  const [prior, setPrior] = useState<File>()
  const [sampleMode, setSampleMode] = useState(false)
  const revision = useRef(0)
  useEffect(() => {
    if ((!issue && !record) || !window.matchMedia('(max-width:830px)').matches) return
    const result = document.getElementById(issue ? 'audit-error' : 'audit-result')
    result?.scrollIntoView({ block: 'start' })
  }, [issue, record])
  function reset() {
    revision.current++
    setIssue('')
    setRecord(undefined)
    setBusy(false)
  }
  async function run(mode: 'file' | 'sample' | 'tamper') {
    if (busy) return
    const request = ++revision.current
    setSampleMode(mode !== 'file')
    setBusy(true)
    setIssue('')
    setRecord(undefined)
    try {
      const demo = mode !== 'file'
      const issuer = demo ? sample.public_key : key.trim().toLowerCase()
      let input: ArrayBuffer
      if (demo) {
        const copy = structuredClone(sample)
        if (mode === 'tamper') copy.payload.remainingCents = Number(copy.payload.remainingCents) + 1
        input = new TextEncoder().encode(JSON.stringify(copy)).buffer
      } else {
        if (
          !file ||
          !file.size ||
          file.size > limit ||
          (prior && (!prior.size || prior.size > limit))
        )
          throw new Error(
            'Check the selected files. Each audit must be a nonempty JSON file up to 4 MiB.',
          )
        if (!/^[0-9a-f]{64}$/.test(issuer))
          throw new Error(
            'Enter a 64-character Ed25519 public key from your operator under Signing key.',
          )
        input = await file.arrayBuffer()
      }
      const previous = !demo && prior ? await prior.arrayBuffer() : undefined
      const result = await verifyAudit(input, issuer, previous)
      if (request === revision.current)
        setRecord({ ...result, issuer, sample: demo, compared: Boolean(previous) })
    } catch (err) {
      if (request === revision.current)
        setIssue(
          err instanceof Error
            ? err.message
            : 'The check failed. Use the original signed files and trusted key.',
        )
    } finally {
      if (request === revision.current) setBusy(false)
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    void run('file')
  }
  return (
    <Frame
      bar={
        <Link href="/workspace" className="light" prefetch={false}>
          Open workspace <ArrowRight />
        </Link>
      }
    >
      <main className={s.main + ' ' + v.main}>
        <div className={v.intro}>
          <div className={s.crumb}>
            <LockKeyhole /> Finance review · Files stay on your device
          </div>
          <h1>Verify a launch audit</h1>
          <p>Check the signature and rebuild the client’s balance from each recorded decision.</p>
        </div>
        <div className={v.grid}>
          <form className={s.stack + ' ' + v.panel} onSubmit={submit}>
            <label>
              Signed audit{' '}
              <input
                id="audit-file"
                type="file"
                disabled={busy}
                accept=".json,application/json"
                required
                onChange={(e) => {
                  reset()
                  setFile(e.currentTarget.files?.[0])
                }}
              />
            </label>
            <label>
              Earlier audit (optional)
              <input
                id="prior-file"
                type="file"
                disabled={busy}
                accept=".json,application/json"
                onChange={(e) => {
                  reset()
                  setPrior(e.currentTarget.files?.[0])
                }}
              />
            </label>
            <small>
              Include a saved audit from the same workspace to check for missing or rewritten
              history.
            </small>
            <details className={v.key} open={!pin || undefined}>
              <summary>Signing key · {key === pin && pin ? 'This deployment' : 'Custom'}</summary>
              <label>
                Trusted Ed25519 public key
                <input
                  id="issuer-key"
                  disabled={busy}
                  value={key}
                  autoComplete="off"
                  spellCheck={false}
                  onChange={(e) => {
                    reset()
                    setKey(e.target.value)
                  }}
                />
              </label>
              <small>
                Confirm the key with the operator through a separate channel. Never trust a key
                supplied only in the file.
              </small>
              {pin && key !== pin && (
                <button
                  className="link"
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    reset()
                    setKey(pin)
                  }}
                >
                  Restore deployment key
                </button>
              )}
            </details>
            <button id="verify-audit" className="main-action" disabled={busy || !file}>
              <FileCheck2 />
              <Busy active={busy}>Verify audit</Busy>
            </button>
            <button
              type="button"
              className="light"
              id="audit-sample"
              disabled={busy}
              onClick={() => void run('sample')}
            >
              Try a fictional example <ArrowRight />
            </button>
            <a className="link" href={guidance} target="_blank" rel="noreferrer">
              Independent verification guide <ArrowUpRight />
            </a>
          </form>
          {record ? (
            <Statement result={record} tamper={() => void run('tamper')} />
          ) : issue ? (
            <div id="audit-error" role="alert" className={v.failure}>
              <CircleAlert />
              <h2>{sampleMode ? 'Example rejected' : 'Could not verify this audit'}</h2>
              <p>{issue}</p>
              {sampleMode && (
                <button className="light" onClick={() => void run('sample')}>
                  Restore original example
                </button>
              )}
            </div>
          ) : (
            <div className={v.empty} aria-live="polite">
              <div className={v.seal}>
                <FileKey2 />
              </div>
              <h2>{busy ? 'Checking the signed record…' : 'Start with a signed audit'}</h2>
              <p>
                Ask the buyer to download the JSON from <b>Shared limit → Signed audit</b>. You can
                verify it here without opening their workspace.
              </p>
              <div className={v.checks}>
                <span>
                  <Fingerprint /> Verify the issuer’s signature
                </span>
                <span>
                  <ShieldCheck /> Check every reservation against the limit
                </span>
                <span>
                  <FileCheck2 /> Match the original campaign CSV
                </span>
              </div>
            </div>
          )}
        </div>
      </main>
    </Frame>
  )
}
