'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Check,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleHelp,
  CirclePause,
  Download,
  ExternalLink,
  FileCheck2,
  Fingerprint,
  Globe2,
  KeyRound,
  Layers3,
  LoaderCircle,
  LockKeyhole,
  Maximize2,
  PencilLine,
  Radio,
  RefreshCcw,
  ScanLine,
  ShieldCheck,
  Sparkles,
  TreePine,
  Undo2,
  X,
} from 'lucide-react'
import Budget from './Budget'
import Logout, { rememberedReview, rememberReview } from '../app/auth/Logout'
import type { Role } from '../lib/auth'
import Editor from './Editor'
import Evidence from './Evidence'
import Files from './Files'
import type { Campaign, Config, Edits, Field } from './types'
import { download, fields, money, names, post, RequestError, stamp, summary } from './ui'

type View = 'about' | 'history' | 'scope' | 'proof' | 'signature'
const statuses = {
  paused: 'Launch paused',
  ready: 'Ready to activate',
  active: 'Active in simulator',
}
const checks = Object.keys(fields) as Field[]
const errorMessage = (err: unknown) =>
  err instanceof RequestError ? err.message : 'Could not reach the review service. Try again.'

export function Brand() {
  return (
    <span className="brand">
      <svg viewBox="0 0 40 44" fill="none" width="35" height="39" aria-hidden>
        <path d="M20 1 38 8v12c0 10-8 18-18 23C10 38 2 30 2 20V8Z" fill="#2455e4" />
        <path d="M20 1 38 8v12c0 10-8 18-18 23V1Z" fill="#163fbe" />
        <path
          d="M20 8c0 7-3 11-12 12 9 1 12 5 12 13 1-8 4-12 12-13C24 19 21 15 20 8Z"
          fill="white"
        />
        <path
          d="m24 13 4-4m-16 2 3 3m-3 14 3-3m10 0 3 3"
          stroke="white"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
      <span>
        SantaShield<small>by Aubric</small>
      </span>
    </span>
  )
}

function Vault({
  config,
  onCheck,
  onClose,
}: {
  config: Config
  onCheck: (value: Config['vault_status']) => void
  onClose: () => void
}) {
  const modal = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    const el = modal.current
    el?.showModal()
    return () => el?.close()
  }, [])
  async function verify() {
    setBusy(true)
    try {
      const { vault_status } = await post<Pick<Config, 'vault_status'>>('connect', {})
      onCheck(vault_status)
      setMessage(
        vault_status === 'configured'
          ? 'Account check passed. No signing key was requested.'
          : 'Unlock 1Password and check that CLI integration is enabled.',
      )
    } catch (err) {
      setMessage(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  const connected = config.vault_status === 'configured'
  return (
    <dialog ref={modal} id="vault" onCancel={onClose} aria-labelledby="vault-heading">
      <div className="sheet-head">
        <h2 id="vault-heading">1Password signing</h2>
        <button className="x" onClick={onClose} aria-label="Close">
          <X />
        </button>
      </div>
      <div className="vault-content">
        <strong>
          <KeyRound />
          {config.sealing
            ? connected
              ? 'Account detected'
              : config.vault_status === 'unavailable'
                ? 'CLI unavailable'
                : 'Connect your account'
            : 'Rehearsal mode'}
        </strong>
        {config.sealing ? (
          <>
            <p>
              Activation signs the exact revision you reviewed. Finance uses a separate key to seal
              the final budget report. Both operations stop if the requested key is unavailable.
            </p>
            <p>
              Unlock 1Password and enable <b>Settings → Developer → Integrate with 1Password CLI</b>
              . Approve the macOS prompt if it appears.
            </p>
            <p className="hint">
              Checking the account does not test either signing key. Only an explicit signing
              request reads its configured field.
            </p>
            <p role="status">{message}</p>
            <button id="connect" className="main-action" disabled={busy} onClick={verify}>
              {busy ? 'Checking…' : 'Check connection'}
              <ArrowRight />
            </button>
          </>
        ) : (
          <p>
            This session uses a simulator without vault authorization. Start the default site with{' '}
            <code>./preview/run</code> to require 1Password.
          </p>
        )}
      </div>
    </dialog>
  )
}

function Creative({ state, edit }: { state: Campaign; edit: () => void }) {
  const detail = useRef<HTMLDialogElement>(null)
  const ad = state.current
  const same = ad.creative_sha256 === state.approved.creative_sha256
  return (
    <section className="creative card" aria-label="Campaign preview">
      <div
        className="art"
        role="img"
        aria-label="Red wooden toy truck carrying a Christmas tree in the snow"
      >
        <span className="picture-label">
          <Layers3 />
          {same ? 'Ad preview' : 'Original creative'}
        </span>
        <button
          className="focus-art"
          onClick={() => detail.current?.showModal()}
          aria-label="View original creative"
        >
          <Maximize2 />
        </button>
      </div>
      <div className="advert">
        <div className="advert-id">
          <span className="tree">
            <TreePine />
          </span>
          <div>
            <b>Evergreen Toys</b>
            <small>
              Sponsored <span>·</span> <Globe2 />
            </small>
          </div>
          <button id="edit" className="link" onClick={edit}>
            <PencilLine />
            Edit publisher
          </button>
        </div>
        <p dir="auto">{ad.copy}</p>
        <div className="domain">
          <Globe2 />
          <span dir="ltr">{ad.destination.replace(/^https:\/\//, '')}</span>
        </div>
      </div>
      <dialog id="art-detail" ref={detail} aria-label="Approved creative">
        <button className="focus-art" aria-label="Close" onClick={() => detail.current?.close()}>
          <X />
        </button>
        <div className="art" role="img" aria-label="Approved holiday toy truck creative" />
      </dialog>
    </section>
  )
}

function Decision({
  state,
  config,
  pending,
  run,
  show,
  edit,
  error,
}: {
  state: Campaign
  config: Config
  pending: boolean
  run: () => void
  show: (view: View) => void
  edit: () => void
  error: string
}) {
  const { status, approved, current, changes } = state
  const paused = status === 'paused'
  const active = status === 'active'
  const delta = current.budget_cents - approved.budget_cents
  const over = delta > 0
  const matchCount = checks.length - changes.length
  const progress =
    Math.min(current.budget_cents, approved.budget_cents) /
    Math.max(current.budget_cents, approved.budget_cents)
  return (
    <section className="decision card" aria-labelledby="decision-title" data-phase={status}>
      <div className="decision-head">
        <span className="decision-icon">
          {paused ? <CirclePause /> : active ? <Radio /> : <CircleCheck />}
        </span>
        <div aria-live="polite">
          <h2 id="decision-title">{statuses[status]}</h2>
          <p>
            {paused
              ? delta
                ? 'The publisher budget differs from the signed approval.'
                : summary(state)
              : active
                ? 'Watching the publisher for changes.'
                : 'All nine fields match. Confirm the launch to continue.'}
          </p>
        </div>
      </div>
      <div id="compare" key={state.revision}>
        <div className="amounts">
          <div>
            <span>Approved budget</span>
            <strong>{money(approved.budget_cents)}</strong>
          </div>
          <ArrowRight />
          <div className={delta ? 'mismatch' : ''}>
            <span>Publisher budget</span>
            <strong
              className={
                current.budget_cents % 100 || current.budget_cents >= 10000000 ? 'small-amount' : ''
              }
            >
              {money(current.budget_cents)}
            </strong>
          </div>
        </div>
        <div className="meter" data-change={Boolean(delta)}>
          <span style={{ width: progress * 100 + '%' }} />
        </div>
        <div className="comparison">
          {delta ? (
            <>
              <span>
                {money(Math.abs(delta))} {over ? 'over' : 'under'} budget
              </span>
              <b>{Number((current.budget_cents / approved.budget_cents).toFixed(2))}× approved</b>
            </>
          ) : (
            <span>
              <Check /> Budget matches approval
            </span>
          )}
        </div>
      </div>
      <div className="check-row">
        <div>
          <b>
            {matchCount} of {checks.length}
          </b>{' '}
          fields match
        </div>
        <button id="scope" className="link" onClick={() => show('scope')}>
          Compare all <ChevronRight />
        </button>
      </div>
      <div className="segments" aria-hidden>
        {checks.map((field) => (
          <span
            key={field}
            title={fields[field]}
            className={changes.some((c) => c.field === field) ? 'diff' : ''}
          />
        ))}
      </div>
      <div className="decision-actions">
        <button className="main-action" id="primary" disabled={pending} onClick={run}>
          {pending ? (
            <>
              <LoaderCircle className="spin" />
              {status === 'ready' && config.sealing ? 'Awaiting 1Password…' : 'Checking…'}
            </>
          ) : paused ? (
            <>
              <Undo2 />
              Restore approved ad
            </>
          ) : active ? (
            <>
              <PencilLine />
              Try a publisher edit
            </>
          ) : config.sealing ? (
            <>
              <KeyRound />
              Authorize with 1Password
            </>
          ) : (
            <>
              Activate in simulator
              <ArrowRight />
            </>
          )}
        </button>
        {state.activation ? (
          <button
            className="light"
            id="receipt"
            onClick={() =>
              download(state.activation!, 'SantaShield-activation-R' + state.revision + '.json')
            }
          >
            <Download />
            Receipt
          </button>
        ) : config.grok && !active ? (
          <button className="light" id="grok" onClick={edit}>
            <Sparkles />
            Draft with Grok
          </button>
        ) : (
          <button className="light" id="signature" onClick={() => show('signature')}>
            <Fingerprint />
            Approval
          </button>
        )}
      </div>
      {error ? (
        <p role="alert" className="failure">
          {error}
        </p>
      ) : (
        <div className="decision-note">
          <LockKeyhole />
          {active
            ? state.activation
              ? 'Signed with a key from 1Password.'
              : 'Simulated activation. No money spent.'
            : paused
              ? 'Activation stays locked until every field matches.'
              : config.sealing
                ? 'Signing covers this revision only. No real spend.'
                : 'Simulator only. No real spend.'}
        </div>
      )}
    </section>
  )
}

const reviewHash = /^#(?:judge|review)=[a-f0-9]{32}$/

// Old publisher and reviewer links used the home page. Fragments are visible
// only in the browser. Only the signed-in hosted home mounts this redirect.
export function LegacyReviewRedirect() {
  useEffect(() => {
    function follow() {
      if (reviewHash.test(location.hash)) location.replace('/review' + location.hash)
    }
    follow()
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])
  return null
}

export default function Desk({ role }: { role?: Role }) {
  const [config, setConfig] = useState<Config | null>(null)
  const [state, setState] = useState<Campaign | null>(null)
  const [judge, setJudge] = useState(false)
  const [view, setView] = useState<View | null>(null)
  const [vault, setVault] = useState(false)
  const [editor, setEditor] = useState(false)
  const [files, setFiles] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [connection, setConnection] = useState<'loading' | 'live' | 'retry' | 'expired'>('loading')
  const session = state?.session_id
  const revision = state?.revision
  const reviewPath = role ? '/review' : '/'

  useEffect(() => {
    const params = new URLSearchParams(location.hash.slice(1))
    const publisher = params.has('judge')
    const id =
      role && !location.hash ? rememberedReview() : params.get(publisher ? 'judge' : 'review')
    const controller = new AbortController()
    const { signal } = controller
    async function init() {
      try {
        if (role && location.hash && location.hash !== '#launch' && !reviewHash.test(location.hash))
          throw new RequestError('This review link is invalid. Start a new review.', 404)
        const [settings, first] = await Promise.all([
          fetch('/config', { cache: 'no-store', redirect: 'error', signal }).then(async (r) => {
            if (r.status === 401) throw new RequestError('Sign in to continue.', 401)
            if (!r.ok) throw new Error()
            return (await r.json()) as Config
          }),
          id !== null
            ? post<Campaign>('read', { session_id: id }, signal)
            : post<Campaign>('start', {}, signal),
        ])
        if (signal.aborted) return
        setConfig(settings)
        setState(first)
        setJudge(publisher)
        setConnection('live')
        if (role) rememberReview(first.session_id)
        history.replaceState(
          null,
          '',
          reviewPath + (publisher ? '#judge=' : '#review=') + first.session_id,
        )
      } catch (err) {
        if (!signal.aborted) {
          if (err instanceof RequestError && err.status === 401) return location.replace('/login')
          setError(errorMessage(err))
          setConnection('expired')
        }
      }
    }
    void init()
    return () => controller.abort()
  }, [role, reviewPath])

  useEffect(() => {
    if (!session || !revision || !state) return
    document.body.dataset.state = state.status
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    async function watch() {
      try {
        const next = await post<Campaign>('sync', { session_id: session, revision }, signal)
        if (signal.aborted) return
        setConnection('live')
        if (next.revision > revision!) {
          setState((old) => newer(old, next))
          setError('')
          return
        }
        timer = window.setTimeout(watch, 100)
      } catch (err) {
        if (signal.aborted) return
        if (err instanceof RequestError && err.status === 401) return location.replace('/login')
        if (err instanceof RequestError && err.status === 404) {
          setError(err.message)
          setConnection('expired')
        } else {
          setConnection('retry')
          timer = window.setTimeout(watch, 2000)
        }
      }
    }
    void watch()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [session, revision, state])

  async function act(action: 'restore' | 'activate' | 'edit', version: number, values?: Edits) {
    setPending(true)
    setError('')
    try {
      const next = await post<Campaign>('act', {
        session_id: session,
        revision: version,
        action,
        values,
      })
      setState((old) => newer(old, next))
    } catch (err) {
      if (err instanceof RequestError && err.status === 409) {
        try {
          const latest = await post<Campaign>('read', { session_id: session })
          setState((old) => newer(old, latest))
        } catch {
          setConnection('retry')
        }
      }
      if (action === 'edit') throw new Error(errorMessage(err))
      setError(errorMessage(err))
    } finally {
      setPending(false)
    }
  }

  function run() {
    if (!state || pending) return
    if (state.status === 'active') {
      setEditor(true)
      return
    }
    void act(state.status === 'paused' ? 'restore' : 'activate', state.revision)
  }

  function restart() {
    history.replaceState(null, '', reviewPath + '#launch')
    location.reload()
  }

  const publisherURL = reviewPath + '#judge=' + session
  const connected = config?.vault_status === 'configured'
  const ready = config && state
  return (
    <>
      <header className="mast">
        <div className="wrap top">
          <Brand />
          <nav aria-label="Workspace">
            {judge ? (
              <a
                className="current"
                target="_blank"
                rel="noopener"
                href={reviewPath + '#review=' + session}
              >
                <ScanLine />
                Review tab
                <ArrowUpRight />
              </a>
            ) : (
              <>
                <span className="current">
                  <ScanLine />
                  Launch review
                </span>
                <Budget config={config} />
                <button id="own" onClick={() => setFiles(true)}>
                  <FileCheck2 />
                  Check my files
                </button>
              </>
            )}
          </nav>
          <div className="utility">
            {role === 'operator' && (
              <a href="/operator" className="link inspector-link">
                <FileCheck2 />
                Verify receipts
              </a>
            )}
            {role ? (
              <Logout role={role} />
            ) : (
              config && (
                <button
                  className="vault-trigger"
                  onClick={() => setVault(true)}
                  data-connected={connected}
                >
                  <span className="keyhole" />
                  {config.sealing ? '1Password' : config.grok ? 'Rehearsal' : 'Offline demo'}
                  {config.sealing && <i />}
                  <ChevronDown />
                </button>
              )
            )}
            {!judge && ready && role !== 'operator' && (
              <button
                id="about"
                title="How SantaShield works"
                aria-label="How SantaShield works"
                onClick={() => setView('about')}
              >
                <CircleHelp />
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="wrap">
        {role && (
          <nav className="review-links" aria-label="SantaShield demos">
            <a className="link" id="review-home" href="/login">
              <ArrowLeft aria-hidden /> Home
            </a>
            <a className="link" id="review-scenario" href="/scenario">
              Test the $5,000 limit <ArrowRight aria-hidden />
            </a>
          </nav>
        )}
        {!ready || connection === 'expired' ? (
          <div className="waiting">
            {connection === 'expired' ? (
              <>
                <p role="alert">{error}</p>
                <button className="main-action" onClick={restart}>
                  Start a new review
                </button>
              </>
            ) : (
              <>
                <LoaderCircle className="spin" />
                Reading the saved campaign…
              </>
            )}
          </div>
        ) : (
          <>
            <div className="heading">
              <div>
                <div className="crumbs">
                  Evergreen Toys <ChevronRight /> Meta Ads <ChevronRight /> <span>US</span>
                </div>
                <h1>
                  {judge ? 'Publisher simulator' : 'Holiday collection'}
                  <span className="sim">Simulation</span>
                </h1>
              </div>
              {!judge && (
                <div className="actions">
                  <button
                    id="restart"
                    title="Start a new review"
                    aria-label="Start a new review"
                    className="light"
                    onClick={restart}
                    disabled={pending}
                  >
                    <RefreshCcw />
                  </button>
                  <a
                    href={publisherURL}
                    id="other"
                    className="light"
                    target="_blank"
                    rel="noopener"
                  >
                    Open publisher
                    <ExternalLink />
                  </a>
                  <button id="proof" className="dark" onClick={() => setView('proof')}>
                    <ShieldCheck />
                    Verify proof
                  </button>
                </div>
              )}
            </div>
            {connection === 'retry' && (
              <p role="status" className="failure">
                Reconnecting to the publisher. This review may be out of date.
              </p>
            )}
            {!judge && (
              <>
                <div className="stage">
                  <Creative state={state} edit={() => setEditor(true)} />
                  <Decision
                    state={state}
                    config={config}
                    pending={pending || connection !== 'live'}
                    run={run}
                    show={setView}
                    edit={() => setEditor(true)}
                    error={error}
                  />
                </div>
                <section className="trail card" aria-label="Launch activity">
                  <div className="trail-top">
                    <h2>
                      <Activity />
                      Activity<span id="count">{state.revision}</span>
                    </h2>
                    {connection === 'live' && (
                      <span className="live">
                        <i />
                        Synced
                      </span>
                    )}
                    <button id="history" className="link" onClick={() => setView('history')}>
                      Full history
                      <ChevronRight />
                    </button>
                  </div>
                  {state.events
                    .slice(-3)
                    .reverse()
                    .map((event) => (
                      <div className="entry" key={event.revision}>
                        <time dateTime={event.at}>{stamp(event.at)}</time>
                        <span className={'marker ' + event.status}>
                          {event.status === 'paused' ? <CirclePause /> : <BadgeCheck />}
                        </span>
                        <div>
                          <b>{names[event.action]}</b>
                          <span>{event.detail}</span>
                        </div>
                        <span className="rev">Rev {String(event.revision).padStart(2, '0')}</span>
                      </div>
                    ))}
                  <div className="entry approval">
                    <time dateTime={state.manifest.payload.signed_at}>
                      {stamp(state.manifest.payload.signed_at)}
                    </time>
                    <span className="marker">
                      <ShieldCheck />
                    </span>
                    <div>
                      <b>Approval verified</b>
                      <span>
                        Aubric evaluation · {state.approved.evaluation_id} ·{' '}
                        {money(state.approved.budget_cents)} approved
                      </span>
                    </div>
                    <button
                      id={
                        state.activation || (config.grok && state.status !== 'active')
                          ? 'signature'
                          : 'approval-detail'
                      }
                      className="link"
                      onClick={() => setView('signature')}
                    >
                      Signature
                      <ArrowUpRight />
                    </button>
                  </div>
                </section>
              </>
            )}
            <Editor
              config={config}
              state={state}
              judge={judge}
              open={editor}
              onClose={() => setEditor(false)}
              publisherURL={publisherURL}
              onSave={(version, values) => act('edit', version, values)}
            />
            {view && (
              <Evidence view={view} config={config} state={state} onClose={() => setView(null)} />
            )}
            <footer>
              <span>Fictional campaign · No real ad spend</span>
              <Link
                prefetch={false}
                href={role ? '/workspace' : 'https://santashield.vercel.app/workspace'}
              >
                Open budget workspace <ArrowUpRight />
              </Link>
              <span>
                Built by{' '}
                <a href="https://aubric.ai" target="_blank" rel="noreferrer">
                  Aubric
                  <ArrowUpRight />
                </a>
              </span>
            </footer>
          </>
        )}
      </main>
      <Files open={files} config={config} onClose={() => setFiles(false)} />
      {config && vault && (
        <Vault
          config={config}
          onClose={() => setVault(false)}
          onCheck={(vault_status) => setConfig({ ...config, vault_status })}
        />
      )}
    </>
  )
}

function newer(current: Campaign | null, next: Campaign) {
  return current?.session_id === next.session_id && current.revision < next.revision
    ? next
    : current
}
