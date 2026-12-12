'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { verifyLaunchFiles } from '../lib/files'
import type { Config } from './types'
import { Icon, fields, fmt } from './ui'

type Props = { config: Config | null; open: boolean; onClose: () => void }
type Result = { ok: boolean; text: string }
const uploads = [
  ['manifest', 'Signed manifest · JSON'],
  ['settings', 'Launch settings · JSON'],
  ['creative', 'Final creative'],
  ['copy', 'Final copy · UTF-8'],
] as const

function file(data: FormData, name: string) {
  const entry = data.get(name)
  if (!(entry instanceof File)) throw new Error('Missing file')
  return entry
}

export default function Files({ config, open, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const keyInput = useRef<HTMLInputElement>(null)
  const output = useRef<HTMLDivElement>(null)
  const generation = useRef(0)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    const el = dialog.current
    if (open && el && !el.open) el.showModal()
    if (!open && el?.open) el.close()
  }, [open])

  useEffect(() => {
    if (result && open) output.current?.scrollIntoView({ block: 'nearest' })
  }, [result, open])

  function dismiss() {
    generation.current++
    form.current?.reset()
    setResult(null)
    setBusy(false)
    dialog.current?.close()
    onClose()
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const id = ++generation.current
    const data = new FormData(event.currentTarget)
    setBusy(true)
    setResult(null)
    try {
      const { matched, differences } = await verifyLaunchFiles({
        manifest: file(data, 'manifest'),
        creative: file(data, 'creative'),
        copy: file(data, 'copy'),
        settings: file(data, 'settings'),
        publicKey: keyInput.current?.value ?? '',
      })
      if (id !== generation.current) return
      const details = differences.map(({ field, approved, current }) => {
        if (field === 'copy_sha256') return 'Ad copy changed'
        if (field === 'creative_sha256') return 'Creative changed'
        return fields[field] + ' ' + fmt(field, approved) + ' → ' + fmt(field, current)
      })
      setResult({
        ok: matched,
        text: matched
          ? 'Verified. Both files and all seven settings match the signed approval.'
          : 'Hold this export. ' + details.join(' · '),
      })
    } catch {
      if (id === generation.current)
        setResult({
          ok: false,
          text: 'Could not verify this export. Check the trusted key, signed manifest and file formats.',
        })
    } finally {
      if (id === generation.current) setBusy(false)
    }
  }

  return (
    <dialog
      id="files"
      aria-labelledby="files-title"
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault()
        dismiss()
      }}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return
        const r = e.currentTarget.getBoundingClientRect()
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
          dismiss()
      }}
    >
      <div className="sheet-head">
        <h2 id="files-title">Check a campaign export</h2>
        <button className="x" type="button" aria-label="Close" onClick={dismiss}>
          <Icon name="cross" />
        </button>
      </div>
      <form
        id="local-check"
        method="dialog"
        ref={form}
        onSubmit={submit}
        onInput={() => setResult(null)}
      >
        <p>
          Check a SantaShield approval against your final ad in this browser. No files leave your
          device.
        </p>
        <div className="sample">
          <a download href="/example.zip">
            <Icon name="down" />
            Download sample ZIP
          </a>
          <button
            id="sample-key"
            type="button"
            disabled={busy || !config}
            onClick={() => {
              if (keyInput.current) keyInput.current.value = config?.approval_key ?? ''
              setResult(null)
            }}
          >
            Use sample key
          </button>
        </div>
        <label>
          Trusted approval key
          <input
            id="trusted-key"
            ref={keyInput}
            type="text"
            placeholder="64 hexadecimal characters"
            autoComplete="off"
            spellCheck={false}
            pattern="[0-9a-fA-F]{64}"
            required
            disabled={busy}
          />
        </label>
        <small>
          Get the public key separately from your reviewer. The sample key is for the fictional
          campaign only.
        </small>
        <div className="uploads">
          {uploads.map(([name, label]) => (
            <label key={name}>
              {label}
              <input id={name + '-file'} name={name} type="file" required disabled={busy} />
            </label>
          ))}
        </div>
        <details>
          <summary>Which files do I need?</summary>
          <small>
            Unzip the sample and select all four files to try it. For a real check, supply a signed
            ad-clearance-v1 manifest and your final files. The settings JSON needs exactly platform,
            market, ad_account, destination, evaluation_id, currency and budget_cents. A match only
            covers the files you select.
          </small>
        </details>
        <div
          id="match-result"
          ref={output}
          role="status"
          hidden={!result}
          data-ok={result ? (result.ok ? 'yes' : 'no') : undefined}
        >
          {result?.text}
        </div>
        <button className="main-action" id="verify-files" type="submit" disabled={busy}>
          <Icon name="scan-eye" />
          {busy ? 'Verifying…' : 'Verify on device'}
        </button>
      </form>
    </dialog>
  )
}
