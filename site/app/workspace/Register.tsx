'use client'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  CircleAlert,
  FileSpreadsheet,
  KeyRound,
  LogOut,
  Plus,
  RefreshCw,
  Search,
  Settings2,
} from 'lucide-react'
import type {
  Action,
  BudgetRow,
  Campaign,
  Check as Snapshot,
  Guest,
  Reply,
  Workspace,
} from '../../lib/register-types'
import {
  api,
  amount,
  Busy,
  CopyValue,
  day,
  ErrorLine,
  field,
  Frame,
  Issue,
  RequestForm,
  Sheet,
  stamp,
  Summary,
} from './Controls'
import { Compare, Report } from './Reports'
import Releases, { type ReleaseControls, saveAudit } from './Releases'
import s from './workspace.module.css'

type Panel =
  | { kind: 'access'; code: string }
  | { kind: 'new'; prefill?: BudgetRow }
  | { kind: 'share'; guest: Guest }
  | { kind: 'details' | 'replace' | 'revoke'; campaign: Campaign }
  | { kind: 'settings' | 'compare' }
  | { kind: 'report'; check: Snapshot }

const states = {
  pending: 'Pending',
  approved: 'Approved',
  declined: 'Declined',
  revoked: 'Revoked',
  expired: 'Expired',
}
const problems = (check: Snapshot) => check.rows.filter((row) => row.reasons.length).length

function Welcome({
  enter,
  error,
  busy,
}: {
  enter: (action: Action) => void
  error: string
  busy: boolean
}) {
  const [login, setLogin] = useState(false)
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    enter(
      login
        ? { action: 'login', code: field(form, 'code') }
        : { action: 'create', name: field(form, 'name') },
    )
  }
  return (
    <Frame
      bar={
        <button
          disabled={busy}
          className="light"
          id={login ? 'create-instead' : 'returning-user'}
          onClick={() => setLogin(!login)}
        >
          {login ? <Plus /> : <KeyRound />}
          {login ? 'New workspace' : 'Use access code'}
        </button>
      }
    >
      <main className={s.welcome}>
        <div className={s.lead}>
          <div className={s.kicker}>Campaign budgets</div>
          <h1>{login ? 'Open your workspace' : 'Get the budget approved before launch.'}</h1>
          <p>
            {login
              ? 'Sign in to see client decisions and compare the latest ad settings.'
              : 'Give your client a single campaign to sign off. Then check the numbers your team entered in the ad platform.'}
          </p>
          <form className={s.stack} onSubmit={submit}>
            {login ? (
              <label key="code">
                Workspace access code
                <input
                  id="workspace-code"
                  type="password"
                  name="code"
                  required
                  autoComplete="current-password"
                  spellCheck={false}
                  maxLength={128}
                />
              </label>
            ) : (
              <label key="name">
                Workspace name
                <input
                  id="workspace-name"
                  type="text"
                  name="name"
                  autoComplete="organization"
                  placeholder="Agency or team name"
                  maxLength={100}
                  required
                />
              </label>
            )}
            <ErrorLine text={error} />
            <button
              id={login ? 'open-workspace' : 'create-workspace'}
              disabled={busy}
              className="main-action"
            >
              <Busy active={busy}>{login ? 'Open workspace' : 'Create workspace'}</Busy>
              <ArrowRight />
            </button>
            <small>
              {login
                ? 'Your access code was shown when the workspace was created.'
                : 'You’ll get a private access code. Keep it in a password manager to sign back in.'}
            </small>
          </form>
        </div>
        <aside className={s.example} aria-label="Example budget check">
          <div className={s.line}>
            <span className={s.cap}>Example comparison</span>
            <span className={s.flag}>Needs review</span>
          </div>
          <h2>Holiday collection</h2>
          <p>Evergreen Toys · Lifetime budget</p>
          <dl className={s.prices}>
            <dt>Approved by client</dt>
            <dd>$5,000</dd>
            <dt>Ad platform export</dt>
            <dd>$50,000</dd>
            <dt>Over budget</dt>
            <dd>+$45,000</dd>
          </dl>
          <p>
            A buyer can correct the amount before going live. SantaShield never changes ad settings.
          </p>
        </aside>
      </main>
    </Frame>
  )
}

function Queue({
  workspace: w,
  show,
  controls,
}: {
  workspace: Workspace
  show: (panel: Panel) => void
  controls: ReleaseControls
}) {
  const [tab, setTab] = useState<'approvals' | 'history' | 'releases'>('approvals')
  const [filter, setFilter] = useState('')
  const [query, setQuery] = useState('')
  const rows = w.campaigns.filter(
    (c) =>
      (!filter || filter === c.status) &&
      [c.client, c.name, c.accountId, c.campaignId, c.decision?.by]
        .join(' ')
        .toLowerCase()
        .includes(query.toLowerCase().trim()),
  )
  const pending = w.campaigns.filter((c) => c.status === 'pending').length
  const latest = w.checks[0]
  const flagged = new Map(
    latest?.rows.flatMap(({ plan, reasons }) =>
      plan && reasons.length ? [[plan.id, reasons[0]] as const] : [],
    ),
  )
  return (
    <>
      <div className={s.titleBar}>
        <h1>Campaign budgets</h1>
        <div className={s.buttons}>
          <button className="light" id="compare-budgets" onClick={() => show({ kind: 'compare' })}>
            <FileSpreadsheet />
            Compare CSV
          </button>
          <button className="main-action" id="new-request" onClick={() => show({ kind: 'new' })}>
            <Plus />
            Request approval
          </button>
        </div>
      </div>
      <div className={s.tabs}>
        <button aria-pressed={tab === 'approvals'} onClick={() => setTab('approvals')}>
          Approvals <span>{w.campaigns.length}</span>
        </button>
        <button
          aria-pressed={tab === 'releases'}
          id="release-tab"
          onClick={() => setTab('releases')}
        >
          Shared limit {w.releases?.uncertainCents ? <span>Review</span> : null}
        </button>
        <button aria-pressed={tab === 'history'} id="history-tab" onClick={() => setTab('history')}>
          History <span>{w.checks.length}</span>
        </button>
      </div>
      {tab === 'releases' ? (
        <Releases workspace={w} controls={controls} />
      ) : tab === 'history' ? (
        <section className={s.table}>
          {!w.checks.length ? (
            <div className={s.empty}>
              <h2>No comparisons yet</h2>
              <p>Upload a campaign export to check it against your approvals.</p>
              <button className="link" onClick={() => show({ kind: 'compare' })}>
                Compare a CSV <ArrowRight />
              </button>
            </div>
          ) : (
            <>
              <div className={s.historyHead}>
                <span>Checked at</span>
                <span>Result</span>
                <span>Rows</span>
                <span>Source SHA-256</span>
              </div>
              {w.checks.map((check) => (
                <button
                  key={check.id}
                  className={s.historyRow + ' check-link'}
                  onClick={() => show({ kind: 'report', check })}
                >
                  <span>{stamp(check.at)}</span>
                  <span>
                    {problems(check) ? (
                      <span className={s.flag}>{problems(check)} need review</span>
                    ) : (
                      <span className={s.ok}>All matched</span>
                    )}
                  </span>
                  <span>
                    {check.rows.length} {check.rows.length === 1 ? 'row' : 'rows'}
                  </span>
                  <code>{check.digest.slice(0, 12)}…</code>
                  <ChevronRight />
                </button>
              ))}
              <div className={s.bottom}>
                Up to 30 recent comparisons within 3 MiB. Export any records you need to keep.
              </div>
            </>
          )}
        </section>
      ) : (
        <>
          {latest && (
            <button
              className={s.latest}
              data-review={!!problems(latest)}
              onClick={() => show({ kind: 'report', check: latest })}
            >
              {problems(latest) ? <CircleAlert /> : <Check />}
              <b>
                Last CSV ·{' '}
                {problems(latest)
                  ? problems(latest) + ' of ' + latest.rows.length + ' flagged'
                  : 'All matched'}
              </b>
              <span>{stamp(latest.at)}</span>
              <strong>
                View report <ArrowRight />
              </strong>
            </button>
          )}
          {!w.campaigns.length ? (
            <section className={s.first}>
              <h2>Request your first approval</h2>
              <p>
                Start with a campaign in draft. You’ll need the ad account ID, campaign ID and
                budget from the client’s media plan.
              </p>
              <button className="link" onClick={() => show({ kind: 'new' })}>
                Enter campaign details <ArrowRight />
              </button>
              <ol>
                <li>
                  <b>Share the request</b>
                  <p>Send your client a private link for one campaign.</p>
                </li>
                <li>
                  <b>Check the export</b>
                  <p>Compare the daily or lifetime budget with the client’s decision.</p>
                </li>
                <li>
                  <b>Stay within the client’s limit</b>
                  <p>Reserve lifetime budgets across accounts and record launch outcomes.</p>
                </li>
              </ol>
            </section>
          ) : (
            <section className={s.table} aria-label="Campaign approvals">
              <div className={s.toolbar}>
                <div className={s.search}>
                  <Search />
                  <input
                    type="search"
                    aria-label="Search campaigns"
                    value={query}
                    placeholder="Campaign, client or ID"
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </div>
                <select
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  aria-label="Filter by status"
                >
                  <option value="">All statuses</option>
                  {Object.entries(states).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className={s.rowHead}>
                <span>Campaign</span>
                <span>Client</span>
                <span>Budget</span>
                <span>Valid through</span>
                <span>Client decision</span>
              </div>
              {rows.map((c) => (
                <button
                  key={c.id}
                  data-status={c.status}
                  className={s.row}
                  onClick={() => show({ kind: 'details', campaign: c })}
                >
                  <span>
                    <b>{c.name}</b>
                    <small>
                      {c.campaignId}
                      {flagged.has(c.id) && (
                        <strong className={s.rowFlag}> · CSV · {flagged.get(c.id)}</strong>
                      )}
                    </small>
                  </span>
                  <span>{c.client}</span>
                  <span>
                    <b>{amount(c)}</b>
                    <small>{c.basis === 'lifetime' ? 'Lifetime' : 'Daily'}</small>
                  </span>
                  <span>{day(c.validThrough)}</span>
                  <span>
                    <span className={s.status} data-kind={c.status}>
                      {states[c.status]}
                    </span>
                  </span>
                  <ChevronRight />
                </button>
              ))}
              {!rows.length && (
                <div className={s.empty}>
                  <h2>No results</h2>
                  <button
                    className="link"
                    onClick={() => {
                      setQuery('')
                      setFilter('')
                    }}
                  >
                    Clear filters
                  </button>
                </div>
              )}
              <div className={s.bottom}>
                {rows.length} of {w.campaigns.length} requests · {pending} pending in this workspace
              </div>
            </section>
          )}
        </>
      )}
    </>
  )
}

export default function Register() {
  const [ready, setReady] = useState(false)
  const [work, setWork] = useState<Workspace>()
  const owner = useRef<string | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [panel, setPanel] = useState<Panel>()
  const revision = useRef(0)
  const locked = useRef(false)
  const show = useCallback((next?: Panel) => {
    setPanel(next)
    setError('')
    revision.current++
  }, [])
  const reset = useCallback(() => {
    owner.current = undefined
    show()
    setWork(undefined)
  }, [show])
  const load = useCallback(
    async (auto: boolean) => {
      if (locked.current) return
      const number = ++revision.current
      try {
        const data = await api({ action: 'load' })
        if (revision.current !== number) return
        if (owner.current && data.workspaceId !== owner.current) {
          location.reload()
          return
        }
        owner.current = data.workspaceId
        setWork(data.workspace)
        if (!auto) setError('')
      } catch (err) {
        if (revision.current !== number) return
        if (err instanceof Issue && err.status === 401) reset()
        else if (!auto) setError((err as Error).message)
      } finally {
        setReady(true)
      }
    },
    [reset],
  )
  useEffect(() => {
    const initial = window.setTimeout(() => void load(false), 0)
    return () => window.clearTimeout(initial)
  }, [load])
  const waiting = work?.campaigns.some((c) => c.status === 'pending')
  useEffect(() => {
    if (!work || panel || busy) return
    function refresh() {
      if (document.visibilityState === 'visible') void load(true)
    }
    window.addEventListener('focus', refresh)
    const timer =
      work.releases || waiting ? window.setInterval(refresh, work.releases ? 15000 : 30000) : null
    return () => {
      window.removeEventListener('focus', refresh)
      if (timer) window.clearInterval(timer)
    }
  }, [work, panel, busy, load, waiting])
  async function act(action: Action) {
    if (locked.current) return false
    revision.current++
    locked.current = true
    setError('')
    setBusy(true)
    try {
      const data: Reply = await api(action, owner.current)
      if (action.action === 'logout' || action.action === 'erase') {
        reset()
        return true
      }
      if (data.audit) saveAudit(data.audit)
      if (data.workspace) {
        owner.current = data.workspaceId
        setWork(data.workspace)
      }
      if (data.code) show({ kind: 'access', code: data.code })
      else if (data.guest) show({ kind: 'share', guest: data.guest })
      else if (action.action === 'compare' && data.workspace?.checks[0])
        show({ kind: 'report', check: data.workspace.checks[0] })
      else show()
      return true
    } catch (err) {
      if (err instanceof Issue && err.status === 401 && work) reset()
      setError((err as Error).message)
      return false
    } finally {
      locked.current = false
      setBusy(false)
    }
  }
  if (!ready)
    return (
      <Frame>
        <main className={s.solo}>
          <p role="status">Opening workspace…</p>
        </main>
      </Frame>
    )
  if (!work) return <Welcome error={error} enter={act} busy={busy} />
  const close = () => show()
  const head = (
    <div className={s.tools}>
      <button
        id="manage-workspace"
        title="Workspace settings"
        aria-label="Workspace settings"
        disabled={busy}
        onClick={() => show({ kind: 'settings' })}
      >
        <Settings2 />
        <span>{work.name}</span>
      </button>
      <button
        id="workspace-logout"
        disabled={busy}
        onClick={() => act({ action: 'logout' })}
        title="Sign out of workspace"
        aria-label="Sign out of workspace"
      >
        <LogOut />
      </button>
    </div>
  )
  return (
    <Frame bar={head}>
      <main className={s.main}>
        <div className={s.line}>
          <span className={s.crumb}>
            {work.name} <ChevronRight /> Paid media
          </span>
          <button
            className="link"
            id="refresh-workspace"
            disabled={busy}
            onClick={() => act({ action: 'load' })}
          >
            <RefreshCw className={busy ? 'spin' : ''} />
            Refresh
          </button>
        </div>
        {!panel && <ErrorLine text={error} />}
        <Queue workspace={work} show={show} controls={{ act, busy, error, clear: close }} />
        <div className={s.foot}>
          Budget checks use uploaded settings. No ads are published, changed or paused.
        </div>
      </main>
      {panel?.kind === 'access' && (
        <Sheet title="Save your access code">
          <div className={s.stack}>
            <p>
              This code opens the full workspace on any device. Save it in your password manager
              now. It appears only once.
            </p>
            <CopyValue text={panel.code} id="access-code" label="Private workspace code" />
            <small>
              Share approval links with clients. Keep this code private. We cannot recover a lost
              code.
            </small>
            <button id="saved-code" className="main-action" onClick={close}>
              I saved my code <ArrowRight />
            </button>
          </div>
        </Sheet>
      )}
      {panel?.kind === 'new' && (
        <Sheet title="Request budget approval" close={close} busy={busy}>
          <RequestForm
            busy={busy}
            error={error}
            prefill={panel.prefill}
            add={(plan) => act({ action: 'add', plan })}
          />
        </Sheet>
      )}
      {panel?.kind === 'share' && (
        <Sheet title="Share with your reviewer" close={close}>
          <div className={s.stack}>
            <p>
              Send this one-use link to the person who can approve{' '}
              <b>{work.campaigns.find((c) => c.id === panel.guest.id)?.name}</b>. Anyone with the
              link can submit a decision and enter a name.
            </p>
            <CopyValue
              id="approval-link"
              label="Private approval link"
              text={
                location.origin +
                '/approve#' +
                [panel.guest.workspaceId, panel.guest.id, panel.guest.token].join('.')
              }
            />
            <small>
              Valid for up to seven days. Reviewer names are self-reported. Creating a replacement
              link disables this one.
            </small>
            <button className="main-action" id="close-link" onClick={close}>
              Done
            </button>
          </div>
        </Sheet>
      )}
      {panel?.kind === 'details' && (
        <Sheet title={states[panel.campaign.status] + ' request'} close={close}>
          <div className={s.stack}>
            <Summary campaign={panel.campaign} />
            <dl className={s.details}>
              <dt>Requested</dt>
              <dd>{stamp(panel.campaign.createdAt)}</dd>
              {panel.campaign.status === 'pending' && (
                <>
                  <dt>Link expires</dt>
                  <dd>{stamp(panel.campaign.linkExpiresAt)}</dd>
                </>
              )}
              {panel.campaign.decision && (
                <>
                  <dt>Reviewer</dt>
                  <dd>{panel.campaign.decision.by} (self-reported)</dd>
                  <dt>{states[panel.campaign.decision.result]}</dt>
                  <dd>{stamp(panel.campaign.decision.at)}</dd>
                  {panel.campaign.decision.note && (
                    <>
                      <dt>Note</dt>
                      <dd>{panel.campaign.decision.note}</dd>
                    </>
                  )}
                </>
              )}
              {panel.campaign.revokedAt && (
                <>
                  <dt>Revoked</dt>
                  <dd>{stamp(panel.campaign.revokedAt)}</dd>
                </>
              )}
            </dl>
            <div className={s.buttons}>
              {['pending', 'approved'].includes(panel.campaign.status) ? (
                <button
                  className="light"
                  onClick={() => show({ kind: 'revoke', campaign: panel.campaign })}
                >
                  Revoke
                </button>
              ) : (
                <button
                  className="main-action"
                  onClick={() => show({ kind: 'new', prefill: panel.campaign })}
                >
                  Request again
                </button>
              )}
              {panel.campaign.status === 'pending' && (
                <button
                  className="main-action"
                  onClick={() => show({ kind: 'replace', campaign: panel.campaign })}
                >
                  Replace link
                </button>
              )}
              {panel.campaign.status === 'approved' && (
                <button className="main-action" onClick={() => show({ kind: 'compare' })}>
                  Compare CSV
                </button>
              )}
            </div>
          </div>
        </Sheet>
      )}
      {(panel?.kind === 'replace' || panel?.kind === 'revoke') && (
        <Sheet
          title={panel.kind === 'replace' ? 'Replace approval link?' : 'Revoke request?'}
          close={close}
          busy={busy}
        >
          <div className={s.stack}>
            <p>
              The existing link for <b>{panel.campaign.name}</b> will stop working.{' '}
              {panel.kind === 'revoke'
                ? 'This budget will no longer be valid for future comparisons. Existing reports will stay in history.'
                : 'You will need to send the new link to the reviewer.'}
            </p>
            <ErrorLine text={error} />
            <div className={s.buttons}>
              <button className="light" disabled={busy} onClick={close}>
                Cancel
              </button>
              <button
                disabled={busy}
                className="dark"
                onClick={() =>
                  act({
                    action: panel.kind === 'replace' ? 'reissue' : 'revoke',
                    id: panel.campaign.id,
                  })
                }
              >
                {panel.kind === 'replace' ? 'Create new link' : 'Revoke request'}
              </button>
            </div>
          </div>
        </Sheet>
      )}
      {panel?.kind === 'compare' && (
        <Sheet title="Compare campaign budgets" close={close} busy={busy}>
          <Compare busy={busy} error={error} run={act} />
        </Sheet>
      )}
      {panel?.kind === 'report' && (
        <Sheet title="Budget comparison" closeId="close-report" close={close} wide>
          <Report
            name={work.name}
            check={panel.check}
            request={(row) => show({ kind: 'new', prefill: row })}
          />
        </Sheet>
      )}
      {panel?.kind === 'settings' && (
        <Sheet title="Workspace settings" busy={busy} close={close}>
          <form
            className={s.stack}
            onSubmit={(e) => {
              e.preventDefault()
              void act({ action: 'erase', code: field(new FormData(e.currentTarget), 'code') })
            }}
          >
            <h2>{work.name}</h2>
            <p>
              {work.campaigns.length} of 100 requests · {work.checks.length} saved comparisons
            </p>
            <p>
              Up to 30 reports are retained within 3 MiB. Reports contain campaign settings,
              reviewer names and notes. The original CSV file is discarded.
            </p>
            <h3>Delete workspace</h3>
            <p>
              This permanently removes every request, decision, comparison and launch record from
              this workspace and disables all review links. Download the reports and signed audit
              you need first.
            </p>
            <label>
              Enter your access code to confirm
              <input
                required
                id="erase-code"
                name="code"
                autoComplete="off"
                type="password"
                maxLength={128}
              />
            </label>
            <ErrorLine text={error} />
            <div className={s.buttons}>
              <button type="button" className="light" disabled={busy} onClick={close}>
                Cancel
              </button>
              <button className="dark" id="erase-workspace" disabled={busy}>
                Delete workspace
              </button>
            </div>
          </form>
        </Sheet>
      )}
    </Frame>
  )
}
