'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import type { Campaign, Config, Edits } from './types'
import { Icon, post, summary } from './ui'

type Props = {
  config: Config
  state: Campaign
  judge: boolean
  open: boolean
  onClose: () => void
  onSave: (revision: number, values: Edits) => Promise<void>
  publisherURL: string
}

type Draft = Required<Omit<Edits, 'budget_cents'>> & { budget: string; revision: number }
type Suggestion = { revision: number; values: Pick<Edits, 'copy' | 'budget_cents'> }
type Message = { revision: number; text: string; error?: boolean }

const status = {
  active: 'Active in simulator',
  ready: 'Awaiting activation',
  paused: 'Launch paused',
}
const initialNote = 'Set the budget to $7,299 and promise free delivery by Christmas.'

function fromAd(ad: Campaign['current'], revision: number): Draft {
  return {
    revision,
    budget: (ad.budget_cents / 100).toFixed(2),
    market: ad.market,
    ad_account: ad.ad_account,
    copy: ad.copy,
    destination: ad.destination,
  }
}

function applySuggestion(draft: Draft, values: Suggestion['values']): Draft {
  const { budget_cents: cents, copy } = values
  if (
    (cents === undefined && copy === undefined) ||
    (cents !== undefined && (!Number.isSafeInteger(cents) || cents < 1 || cents > 100_000_000)) ||
    (copy !== undefined && (typeof copy !== 'string' || !copy.trim() || copy.length > 500))
  ) {
    throw new Error('Could not use this draft. Try a different request.')
  }
  return {
    ...draft,
    budget: cents === undefined ? draft.budget : (cents / 100).toFixed(2),
    copy: copy ?? draft.copy,
  }
}

export default function Editor(props: Props) {
  // A new simulation clears the form. Ordinary publisher revisions must preserve local work.
  return <PublisherForm key={props.state.session_id} {...props} />
}

function PublisherForm({ config, state, judge, open, onClose, onSave, publisherURL }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const latest = useRef(state.revision)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [note, setNote] = useState(initialNote)
  const [expanded, setExpanded] = useState(config.grok)
  const [pending, setPending] = useState<'save' | 'suggest' | null>(null)
  const [message, setMessage] = useState<Message | null>(null)

  // Until the first keystroke, the inputs follow the publisher's live readback.
  const form = draft ?? fromAd(state.current, state.revision)
  const stale = form.revision !== state.revision
  const busy = pending !== null
  const feedback = message?.revision === state.revision ? message : null
  const error =
    stale && pending !== 'save'
      ? 'The publisher changed. Reload the draft before saving.'
      : feedback?.error
        ? feedback.text
        : ''
  const notice = !error && feedback && !feedback.error ? feedback.text : ''

  useEffect(() => {
    latest.current = state.revision
  }, [state.revision])

  useEffect(() => {
    const modal = dialog.current
    if (!modal || !open || judge) return
    modal.showModal()
    modal.scrollTop = 0
    return () => modal.close()
  }, [open, judge])

  function reload() {
    setDraft(null)
    setMessage(null)
  }

  function dismiss() {
    if (busy) return
    reload()
    setExpanded(config.grok)
    onClose()
  }

  function edit(patch: Partial<Draft>) {
    setDraft({ ...form, ...patch })
    setMessage(null)
  }

  function preset(patch: Partial<Draft>) {
    setDraft({ ...fromAd(state.approved, state.revision), ...patch })
    setMessage({
      revision: state.revision,
      text: 'Sample edit loaded from the approved ad. Review it before saving.',
    })
  }

  function failure(text: string) {
    setMessage({ revision: form.revision, text, error: true })
  }

  async function suggest() {
    if (busy || stale || !config.grok) return
    if (!note.trim()) return failure('Enter a fictional instruction.')
    setPending('suggest')
    setMessage(null)
    setDraft(form)
    try {
      const result = await post<Suggestion>('suggest', {
        session_id: state.session_id,
        revision: form.revision,
        consent: true,
        note,
      })
      if (result.revision !== form.revision || latest.current !== form.revision) {
        return failure('Another edit arrived. Reload the draft.')
      }
      setDraft(applySuggestion(form, result.values))
      setExpanded(false)
      setMessage({
        revision: form.revision,
        text: 'Grok drafted a change from the original ad. Check the fields below before saving.',
      })
    } catch (err) {
      failure(err instanceof Error ? err.message : 'Unable to draft an edit.')
    } finally {
      setPending(null)
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || stale) return
    const amount = Number(form.budget) * 100
    const cents = Math.round(amount)
    if (
      !Number.isSafeInteger(cents) ||
      cents < 1 ||
      cents > 100_000_000 ||
      Math.abs(amount - cents) > 1e-6
    ) {
      return failure('Enter a budget from $0.01 to $1,000,000 with up to two decimal places.')
    }
    const edits: Edits = {}
    if (cents !== state.current.budget_cents) edits.budget_cents = cents
    for (const field of ['market', 'ad_account', 'copy', 'destination'] as const) {
      if (form[field] !== state.current[field]) edits[field] = form[field]
    }
    if (!Object.keys(edits).length) return failure('Change at least one field before saving.')
    setPending('save')
    setMessage(null)
    try {
      await onSave(form.revision, edits)
      setDraft(null)
      if (judge) {
        setMessage({
          revision: form.revision + 1,
          text: 'Saved to the simulator. Review the updated launch decision below.',
        })
      } else {
        setExpanded(config.grok)
        onClose()
      }
    } catch (err) {
      failure(err instanceof Error ? err.message : 'Unable to save this draft.')
    } finally {
      setPending(null)
    }
  }

  const controls = (
    <form id="form-edit" autoComplete="off" onSubmit={save} aria-busy={busy}>
      <div className="editor-caption">
        <span>
          Fictional ad · <b id="editing-revision">Revision {form.revision}</b>
        </span>
        <a id="separate" href={publisherURL} target="_blank" rel="noopener" hidden={judge}>
          Second tab <Icon name="expand" />
        </a>
      </div>
      <div className="presets" role="group" aria-label="Try a publisher change">
        <button
          type="button"
          data-example="spend"
          disabled={busy || stale}
          onClick={() => preset({ budget: '50000.00' })}
        >
          $50,000 budget
        </button>
        <button
          type="button"
          data-example="promise"
          disabled={busy || stale}
          onClick={() =>
            preset({ copy: state.approved.copy + ' Guaranteed delivery by Christmas.' })
          }
        >
          New promise
        </button>
        <button
          type="button"
          data-example="swap"
          disabled={busy || stale}
          onClick={() => preset({ destination: 'https://evergreen-deals.example/holiday' })}
        >
          Swap URL
        </button>
      </div>
      <details
        id="ask"
        hidden={!config.grok}
        open={config.grok && expanded}
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>
          <Icon name="sparkles" />
          Draft an edit with Grok
        </summary>
        <label htmlFor="note">Fictional request</label>
        <textarea
          id="note"
          maxLength={500}
          rows={2}
          disabled={busy}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
        <small>
          Grok receives your request and the sample copy and budget. Suggestions use xAI credits.
        </small>
        <button
          id="draft"
          type="button"
          className="light"
          disabled={busy || stale || !config.grok}
          onClick={suggest}
        >
          {pending === 'suggest' ? 'Drafting…' : 'Send to Grok & draft'}
        </button>
      </details>
      <p id="notice" role="status" hidden={!notice}>
        {notice}
      </p>
      <div className="input-row">
        <label>
          Budget · USD
          <input
            id="budget-input"
            type="number"
            required
            min="0.01"
            max="1000000"
            step="0.01"
            disabled={busy}
            value={form.budget}
            onChange={(e) => edit({ budget: e.target.value })}
          />
        </label>
        <label>
          Market
          <input
            id="market-input"
            required
            maxLength={128}
            disabled={busy}
            value={form.market}
            onChange={(e) => edit({ market: e.target.value })}
          />
        </label>
        <label>
          Ad account
          <input
            id="account-input"
            required
            maxLength={128}
            disabled={busy}
            value={form.ad_account}
            onChange={(e) => edit({ ad_account: e.target.value })}
          />
        </label>
      </div>
      <label>
        Ad copy
        <textarea
          id="text-input"
          rows={3}
          maxLength={500}
          required
          disabled={busy}
          value={form.copy}
          onChange={(e) => edit({ copy: e.target.value })}
        />
      </label>
      <label>
        Destination URL
        <input
          id="url-input"
          type="url"
          required
          pattern="https://.+"
          maxLength={2048}
          disabled={busy}
          value={form.destination}
          onChange={(e) => edit({ destination: e.target.value })}
        />
      </label>
      <p id="form-error" role="alert" hidden={!error}>
        {error}
      </p>
      <div className="buttons">
        <button id="reload" type="button" className="light" disabled={busy} onClick={reload}>
          Reload draft
        </button>
        <button id="apply" className="main-action" type="submit" disabled={busy || stale}>
          {pending === 'save' ? 'Saving…' : 'Save to simulator'}
          <Icon name="arrow" />
        </button>
      </div>
    </form>
  )

  if (judge) {
    return (
      <div id="judge">
        <section className="card" id="judge-card">
          {controls}
        </section>
        <div id="live-note" aria-live="polite" data-state={state.status}>
          Revision {state.revision} · {status[state.status]}. {summary(state)}
        </div>
      </div>
    )
  }

  return (
    <dialog
      id="editor"
      ref={dialog}
      aria-labelledby="editor-title"
      onCancel={(e) => {
        e.preventDefault()
        dismiss()
      }}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return
        const box = e.currentTarget.getBoundingClientRect()
        if (
          e.clientX < box.left ||
          e.clientX > box.right ||
          e.clientY < box.top ||
          e.clientY > box.bottom
        ) {
          dismiss()
        }
      }}
    >
      <div className="sheet-head">
        <h2 id="editor-title">Edit publisher</h2>
        <button type="button" className="x" aria-label="Close" disabled={busy} onClick={dismiss}>
          <Icon name="cross" />
        </button>
      </div>
      <div id="slot">{controls}</div>
    </dialog>
  )
}
