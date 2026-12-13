'use client'

import { useState } from 'react'
import Link from 'next/link'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  CircleCheck,
  Copy,
  Gift,
  LockKeyhole,
  Megaphone,
  Plug,
  RotateCcw,
  ScanLine,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { Brand } from '../../components/Desk'
import s from './grok.module.css'

const endpoint = 'https://santashield.vercel.app/mcp'
const protocol = '2025-11-25'
const cases = [
  {
    title: 'Gift order',
    icon: Gift,
    tool: 'check_gift_order',
    scenario: 'payee',
    reference: 'NP-042',
    subject: 'Evergreen Toys',
    subtitle: '100 toys · $500 · One-time order',
    question: 'Did the payee change?',
    context:
      'Santa approved $500 for 100 toys. The new invoice has the same total. Should the agent pay it?',
    prompt:
      'Use SantaShield’s check_gift_order tool with scenario "payee" for order NP-042. Show the decision, the approved account and the checkout account. Then call it again with scenario "original". If either call fails, say so. Do not place an order.',
    next: 'The payee changed. Hold the payment and confirm the account with the supplier.',
  },
  {
    title: 'Ad budget',
    icon: Megaphone,
    tool: 'check_campaign_budget',
    scenario: 'overrun',
    reference: '9876543210',
    subject: 'Holiday collection',
    subtitle: 'Evergreen Toys · Lifetime budget',
    question: 'Can this ad go live?',
    context:
      'The client approved a $5,000 holiday campaign. Check the saved ad before giving the buyer the go-ahead.',
    prompt:
      'Use SantaShield’s check_campaign_budget tool with scenario "overrun". Compare the approved lifetime budget with the publisher’s saved budget. Report the difference. Then check scenario "original". If either check fails, say so. Do not launch an ad.',
    next: 'The saved ad is $45,000 over budget. Hold the launch and have the buyer correct the export.',
  },
] as const
type Story = (typeof cases)[number]
type Result = {
  reference: string
  scenario: string
  decision: 'BLOCKED' | 'MATCH'
  differences: { field: string; approved: string; proposed: string }[]
  summary: string
  synthetic: true
  executed: false
}

async function run(story: Story, original: boolean) {
  const signal = AbortSignal.timeout(25000)
  async function rpc(method: string, params: object, id?: number) {
    const reply = await fetch('/mcp', {
      method: 'POST',
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      signal,
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json, text/event-stream',
        'MCP-Protocol-Version': protocol,
      },
      body: JSON.stringify({ jsonrpc: '2.0', id, method, params }),
    })
    if (!reply.ok) throw new Error()
    if (id === undefined) {
      if (reply.status !== 202) throw new Error()
      return
    }
    const data = await reply.json()
    if (
      data?.jsonrpc !== '2.0' ||
      data.id !== id ||
      data.error ||
      !data.result ||
      data.result.isError
    )
      throw new Error()
    return data.result
  }
  const hello = await rpc(
    'initialize',
    {
      protocolVersion: protocol,
      capabilities: {},
      clientInfo: { name: 'santashield-web', version: '1.0.0' },
    },
    1,
  )
  if (hello.protocolVersion !== protocol) throw new Error()
  await rpc('notifications/initialized', {})
  const catalog = await rpc('tools/list', {}, 2)
  if (
    !catalog.tools.some(
      (t: { name: string; annotations?: { readOnlyHint?: boolean } }) =>
        t.name === story.tool && t.annotations?.readOnlyHint === true,
    )
  )
    throw new Error()
  const scenario = original ? 'original' : story.scenario
  const response = await rpc('tools/call', { name: story.tool, arguments: { scenario } }, 3)
  const result: Result = response.structuredContent
  if (
    !result ||
    result.scenario !== scenario ||
    result.reference !== story.reference ||
    result.executed !== false ||
    result.synthetic !== true ||
    typeof result.summary !== 'string' ||
    !Array.isArray(result.differences) ||
    !result.differences.every(
      (d) => d && [d.field, d.approved, d.proposed].every((v) => typeof v === 'string' && v.length),
    ) ||
    result.decision !== (result.differences.length ? 'BLOCKED' : 'MATCH')
  )
    throw new Error()
  return result
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [status, change] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      change('Copied')
    } catch {
      change('Select the text to copy')
    }
    setTimeout(() => change(''), 2500)
  }
  return (
    <button type="button" aria-live="polite" className={s.copy} onClick={copy}>
      {status === 'Copied' ? <Check /> : <Copy />}
      {status || label}
    </button>
  )
}

export default function Grok() {
  const [story, choose] = useState<Story>(cases[0])
  const [receipt, show] = useState<Result | null>(null)
  const [busy, checking] = useState(false)
  const [failed, fail] = useState(false)
  const approved = receipt?.decision === 'MATCH'
  const restore = receipt?.decision === 'BLOCKED'
  async function verify() {
    if (busy) return
    checking(true)
    fail(false)
    try {
      show(await run(story, restore))
    } catch {
      fail(true)
    } finally {
      checking(false)
    }
  }
  return (
    <main className={s.surface}>
      <header className={s.header}>
        <Link href="/login" prefetch={false} id="grok-home">
          <Brand />
        </Link>
        <Link href="/login" prefetch={false}>
          <ArrowLeft /> Home
        </Link>
      </header>
      <div className={s.heading}>
        <div className={s.eyebrow}>
          <Plug /> Grok Bot connector
        </div>
        <h1>
          Check before <em>Grok Bot acts.</em>
        </h1>
        <p>Test SantaShield here or connect the same two tools to your Bot.</p>
      </div>
      <div className={s.panels}>
        <section className={s.console} aria-label="Test a SantaShield tool">
          <div className={s.switch} role="group" aria-label="Choose an example">
            {cases.map((c) => (
              <button
                key={c.title}
                aria-pressed={c === story}
                disabled={busy}
                onClick={() => {
                  choose(c)
                  show(null)
                  fail(false)
                }}
              >
                <c.icon />
                {c.title}
              </button>
            ))}
          </div>
          <h2>{story.question}</h2>
          <p>{story.context}</p>
          <div className={s.ticket}>
            <div className={s.order}>
              <div className={s.stamp}>
                <story.icon />
              </div>
              <div>
                <strong>{story.subject}</strong>
                <small>{story.subtitle}</small>
              </div>
              <span>{story.reference}</span>
            </div>
            <div aria-live="polite">
              {receipt ? (
                <div id="grok-result" className={s.result} data-match={approved}>
                  <strong>
                    {approved ? <CircleCheck /> : <ShieldAlert />}
                    {approved ? 'Matches the original approval' : 'Blocked'}
                  </strong>
                  {receipt.differences.map((d) => (
                    <div key={d.field} className={s.diff}>
                      <span>
                        <small>Approved</small>
                        {d.approved}
                      </span>
                      <ArrowRight />
                      <span>
                        <small>{d.field}</small>
                        {d.proposed}
                      </span>
                    </div>
                  ))}
                  <p>
                    {approved ? receipt.summary.replace(/^Synthetic example\. /, '') : story.next}
                  </p>
                  <details>
                    <summary>
                      <ChevronDown /> Tool response
                    </summary>
                    <pre>{JSON.stringify(receipt, null, 2)}</pre>
                  </details>
                </div>
              ) : (
                <div className={s.idle}>
                  <ScanLine />
                  <code>{story.tool}</code>
                </div>
              )}
            </div>
            {failed && (
              <p className={s.error} role="alert">
                The check failed. Keep the action on hold and try again.
              </p>
            )}
            <button
              className="main-action"
              id={restore ? 'grok-restore' : approved ? 'grok-retry' : 'grok-run'}
              onClick={verify}
              disabled={busy}
            >
              {busy
                ? 'Checking…'
                : restore
                  ? 'Check the original'
                  : approved
                    ? 'Check the change again'
                    : 'Run the check'}
              {approved ? <RotateCcw /> : <ArrowRight />}
            </button>
          </div>
          <p className={s.note}>
            This browser calls the live MCP server with fictional data. It doesn’t send a chat
            message or spend credits.
          </p>
        </section>
        <section className={s.connect} aria-label="Connect Grok Bot">
          <h2>Try it in Grok Bot</h2>
          <h3>
            <span>1</span> Add SantaShield once
          </h3>
          <p>
            In Grok Bot desktop, choose <b>Connect apps → Add a custom connector</b>. Enter these
            settings and choose <b>Add plugin</b>.
          </p>
          <dl className={s.settings}>
            <div>
              <dt>Name</dt>
              <dd>SantaShield</dd>
            </div>
            <div>
              <dt>Type</dt>
              <dd>Remote HTTPS</dd>
            </div>
            <div>
              <dt>Authentication</dt>
              <dd>Leave blank</dd>
            </div>
          </dl>
          <div className={s.url}>
            <div>
              <span>Server URL</span>
              <code>{endpoint}</code>
            </div>
            <CopyButton label="Copy URL" value={endpoint} />
          </div>
          <h3>
            <span>2</span> Send this request
          </h3>
          <blockquote>{story.prompt}</blockquote>
          <div className={s.actions}>
            <a
              id="grok-open"
              href={'grokbot://app/v1/prompt?text=' + encodeURIComponent(story.prompt)}
            >
              Open in Grok Bot <ArrowUpRight />
            </a>
            <CopyButton key={story.tool} value={story.prompt} label="Copy prompt" />
          </div>
          <p className={s.note}>
            Opens a draft in your primary Bot’s empty message box. You review it and press send. If
            the app doesn’t open, copy the prompt.
          </p>
        </section>
      </div>
      <div className={s.boundary}>
        <LockKeyhole />
        <div>
          <h3>What can the Bot access?</h3>
          <p>
            Only the sample orders and campaigns. The tools can’t read your vault, spend money or
            launch an ad. On desktop, SantaShield uses 1Password to sign the exact revision a person
            approves.
          </p>
        </div>
        <a
          href="https://github.com/ankitshah009/santashield/blob/main/docs/grok-bot.md"
          target="_blank"
          rel="noreferrer"
        >
          <ShieldCheck /> Setup and proof <ArrowUpRight />
        </a>
      </div>
    </main>
  )
}
