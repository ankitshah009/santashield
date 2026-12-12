'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  BadgeCheck,
  CircleX,
  FileCheck2,
  FileJson,
  FileUp,
  Fingerprint,
  History,
  LockKeyhole,
  ReceiptText,
  ShieldCheck,
} from 'lucide-react'
import { limits, verifyReceipt, type Kind, type Verdict } from '../../lib/receipts'

const types = {
  activation: {
    name: 'Activation',
    icon: Fingerprint,
    signer: 'Operator',
    checks: [
      'Campaign approval and operator signature',
      'Budget and campaign identity',
      'Exact revision authorized for activation',
    ],
    limit: '64 KB',
  },
  proof: {
    name: 'Publisher proof',
    icon: History,
    signer: 'Witness',
    checks: [
      'Campaign approval and witness signature',
      'Every recorded edit in sequence',
      'Final publisher state and budget',
    ],
    limit: '16 MB',
  },
  closeout: {
    name: 'Finance closeout',
    icon: ReceiptText,
    signer: 'Finance',
    checks: [
      'Approval, auditor and finance signatures',
      'Each order against its delivery receipt',
      'Revocation, final spend and remaining funds',
    ],
    limit: '2 MB',
  },
}

export default function Inspector() {
  const [kind, setKind] = useState<Kind>('activation')
  const [file, setFile] = useState<File | null>(null)
  const [verdict, setVerdict] = useState<Verdict | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const output = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (error || verdict) output.current?.scrollIntoView({ block: 'nearest' })
  }, [error, verdict])
  const type = types[kind]
  function clear() {
    setVerdict(null)
    setError('')
  }
  function reset(next: Kind) {
    form.current?.reset()
    clear()
    setFile(null)
    setKind(next)
  }
  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!file || busy) return
    clear()
    if (file.size === 0 || file.size > limits[kind]) {
      setError('Choose a nonempty JSON file up to ' + type.limit + '.')
      return
    }
    const data = new FormData(event.currentTarget)
    const read = (key: string) =>
      String(data.get(key) ?? '')
        .trim()
        .toLowerCase()
    const approval = read('approval')
    const signer = read('signer')
    const auditor = kind === 'closeout' ? read('auditor') : undefined
    if (approval === signer || auditor === signer || auditor === approval) {
      setError('Each signer must have a different public key.')
      return
    }
    setBusy(true)
    try {
      setVerdict(await verifyReceipt(file, kind, { approval, signer, auditor }))
    } catch {
      setError(
        'Check the record type, original JSON and trusted public keys. Use a browser with Ed25519 support.',
      )
    } finally {
      setBusy(false)
    }
  }
  const keyProps = {
    type: 'text',
    placeholder: '64 hexadecimal characters',
    autoComplete: 'off',
    spellCheck: false,
    pattern: '[a-fA-F0-9]{64}',
    title: 'Paste the full 64-character Ed25519 public key in hex.',
    required: true,
    disabled: busy,
  }
  return (
    <div className="inspect-layout">
      <form
        id="inspect-record"
        ref={form}
        method="dialog"
        onSubmit={verify}
        onInput={clear}
        autoComplete="off"
        className="card"
      >
        <div role="group" aria-label="Record type" className="inspect-kind">
          {(Object.keys(types) as Kind[]).map((value) => {
            const item = types[value]
            const Icon = item.icon
            return (
              <button
                type="button"
                disabled={busy}
                key={value}
                aria-pressed={value === kind}
                onClick={() => {
                  if (kind !== value) reset(value)
                }}
              >
                <Icon />
                {item.name}
              </button>
            )
          })}
        </div>
        <label className="inspect-file" htmlFor="record-file">
          <input
            id="record-file"
            required
            type="file"
            disabled={busy}
            accept=".json,application/json"
            onChange={(e) => {
              clear()
              setFile(e.target.files?.[0] ?? null)
            }}
          />
          {file ? <FileJson /> : <FileUp />}
          <span>
            <strong>
              {file
                ? file.name
                : 'Choose ' +
                  (kind === 'activation'
                    ? 'an activation receipt'
                    : kind === 'proof'
                      ? 'a publisher proof'
                      : 'a finance closeout')}
            </strong>
            <small>
              {file ? 'Choose a different file' : 'Original JSON · Up to ' + type.limit}
            </small>
          </span>
        </label>
        <div className="inspect-keys">
          <h2>Trusted public keys</h2>
          <p>
            Get each key separately from its signer. Never paste a password, a private key or a key
            copied from this file.
          </p>
          <label>
            Approval key
            <input id="approval-key" name="approval" {...keyProps} />
          </label>
          {kind === 'closeout' && (
            <label>
              Auditor key
              <input id="auditor-key" name="auditor" {...keyProps} />
            </label>
          )}
          <label>
            {type.signer} key
            <input key={kind} id="signer-key" name="signer" {...keyProps} />
          </label>
        </div>
        <div className="inspect-actions">
          <button type="button" disabled={busy} className="light" onClick={() => reset(kind)}>
            Clear
          </button>
          <button id="check-receipt" type="submit" disabled={busy} className="main-action">
            <ShieldCheck />
            {busy ? 'Checking…' : 'Verify on device'}
          </button>
        </div>
      </form>
      <aside>
        <div
          className="inspect-status card"
          ref={output}
          role="status"
          aria-live="polite"
          aria-atomic="true"
          data-result={error ? 'failed' : verdict ? 'verified' : 'idle'}
        >
          {error ? (
            <>
              <CircleX />
              <h2>Could not verify</h2>
              <p>{error}</p>
            </>
          ) : verdict ? (
            <>
              <BadgeCheck />
              <h2>{verdict.title}</h2>
              <p>{verdict.description}</p>
              <dl>
                {verdict.facts.map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd dir="auto">{value}</dd>
                  </div>
                ))}
              </dl>
            </>
          ) : (
            <>
              <FileCheck2 />
              <h2>What gets checked</h2>
              <ol>
                {type.checks.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ol>
            </>
          )}
          <p className="inspect-caveat">
            A valid record confirms what was signed at export. It cannot establish current status,
            real ad delivery or where a key was stored.
          </p>
        </div>
        <p className="inspect-privacy">
          <LockKeyhole />
          Your file and public keys stay in this browser.
        </p>
      </aside>
    </div>
  )
}
