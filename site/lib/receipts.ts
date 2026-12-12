// All inputs stay on the operator's device. Keys must arrive independently of the bundle.
import {
  canonical,
  check,
  checkBundle,
  clearance,
  envelope,
  exact,
  sha256,
  signed,
  text,
  utc,
} from './proof'

export const limits = { activation: 65536, closeout: 2 * 1024 * 1024, proof: 16 * 1024 * 1024 }
export type Kind = keyof typeof limits
export type Pins = { approval: string; signer: string; auditor?: string }
export type Verdict = {
  title: string
  description: string
  facts: [string, string][]
}
type Data = Record<string, unknown>

function positive(value: unknown): asserts value is number {
  check(typeof value === 'number' && Number.isSafeInteger(value) && value > 0)
}

function object(value: unknown): asserts value is Data {
  check(value && typeof value === 'object' && !Array.isArray(value))
}

function memberCount(value: unknown, depth = 0): number {
  check(depth < 20)
  if (typeof value === 'number') check(Number.isSafeInteger(value))
  if (typeof value === 'string') check(!/[\ud800-\udfff]/u.test(value))
  if (!value || typeof value !== 'object') return 0
  let count = 0
  const array = Array.isArray(value)
  for (const key in value) {
    if (!Object.hasOwn(value, key)) continue
    if (!array) count++
    count += memberCount((value as Data)[key], depth + 1)
  }
  return count
}

// Count key separators before parsing to detect duplicates, including escaped aliases.
// Floats and exponents must not be silently rounded to a signed integer by JSON.parse.
function decode(bytes: ArrayBuffer): Data {
  const raw = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
  const data: unknown = JSON.parse(raw)
  object(data)
  let quoted = false
  let members = 0
  for (let i = 0; i < raw.length; i++) {
    const c = raw[i]
    if (quoted && c === '\\') i++
    else if (c === '"') quoted = !quoted
    else if (!quoted) {
      if (c === ':') members++
      if (c === '.' || c === '-' || ((c === 'e' || c === 'E') && /\d/.test(raw[i - 1])))
        check(false)
    }
  }
  check(members === memberCount(data))
  return data
}

function pin(value?: string) {
  check(text(value) && /^[a-f0-9]{64}$/i.test(value))
  return value.toLowerCase()
}

function signature(value: unknown) {
  check(text(value) && /^[a-f0-9]{128}$/.test(value))
}

function digest(value: unknown) {
  return sha256(new TextEncoder().encode(canonical(value)).buffer)
}

async function approval(manifest: unknown, key: string) {
  exact(manifest, envelope)
  check(manifest.public_key === key)
  signature(manifest.signature)
  return clearance(manifest, key)
}

function amount(cents: number) {
  const whole = Math.floor(cents / 100).toLocaleString('en-US')
  return '$' + whole + (cents % 100 ? '.' + String(cents % 100).padStart(2, '0') : '')
}

async function activation(bundle: Data, key: string, signer: string): Promise<Verdict> {
  exact(bundle, [...envelope, 'manifest'])
  const p = bundle.payload
  exact(p, [
    'kind',
    'action',
    'publisher_id',
    'revision',
    'activation_revision',
    'manifest_sha256',
    'evaluation_id',
    'budget_cents',
    'currency',
    'signed_at',
  ])
  check(p.kind === 'santashield-activation-v1' && p.action === 'activate')
  check(text(p.publisher_id) && /^SIM-[a-f0-9]{12}$/.test(p.publisher_id))
  positive(p.revision)
  check(p.revision < 2 ** 31 - 1 && p.activation_revision === p.revision + 1)
  utc(p.signed_at)
  const [approved, hash] = await Promise.all([
    approval(bundle.manifest, key),
    digest(bundle.manifest),
    signed(bundle, signer),
  ])
  check(p.manifest_sha256 === hash && p.evaluation_id === approved.evaluation_id)
  check(p.currency === approved.currency && p.budget_cents === approved.budget_cents)
  return {
    title: 'Activation verified',
    description:
      'The approval and operator signatures cover the same budget and campaign. This confirms authorization for one simulated revision.',
    facts: [
      ['Publisher', p.publisher_id],
      ['Activation revision', String(p.activation_revision)],
      ['Approved budget', amount(approved.budget_cents)],
      ['Signed at', new Date(p.signed_at).toUTCString()],
    ],
  }
}

const auditFields = [
  'kind',
  'pool',
  'scope',
  'cap_cents',
  'reserved_cents',
  'committed_cents',
  'available_cents',
  'revoked',
  'orders',
  'phase',
  'processes',
  'manifest',
  'delivered_cents',
  'receipts',
  'exchange',
  'reconciliation',
  'at',
  'public_key',
  'signature',
]
const lineFields = ['request_id', 'agent', 'cents', 'receipt']

// A closed ledger has no in-flight orders. Match each delivery in both directions
// and recompute the totals instead of trusting a signed "balanced" label.
function reconcile(audit: Data, cap: number) {
  const { pool, orders, exchange, reconciliation } = audit
  check(text(pool) && pool.trim() && audit.revoked === true && audit.phase === 'revoked')
  check(audit.cap_cents === cap && audit.reserved_cents === 0)
  exact(exchange, ['pool', 'revoked', 'delivered_cents', 'receipts'])
  check(exchange.pool === pool && exchange.revoked === true)
  check(Array.isArray(orders) && Array.isArray(exchange.receipts) && exchange.receipts.length > 0)
  check(audit.receipts === exchange.receipts.length)
  const deliveries = new Map<string, Data>()
  const tickets = new Set<string>()
  for (const line of exchange.receipts) {
    exact(line, lineFields)
    const { receipt, request_id: id } = line
    check(text(id) && id.trim() && !deliveries.has(id))
    check(text(receipt) && receipt.trim() && !tickets.has(receipt))
    deliveries.set(id, line)
    tickets.add(receipt)
  }
  const seen = new Set<string>()
  let spent = 0
  for (const order of orders) {
    exact(order, [...lineFields, 'reason', 'status', 'attempts'])
    const { request_id: id, agent, status, cents, reason } = order
    check(text(id) && id.trim() && !seen.has(id))
    seen.add(id)
    positive(cents)
    check(text(agent) && agent.trim())
    if (status === 'denied') {
      check(!deliveries.has(id) && order.receipt === null && order.attempts === 0)
      check(reason === 'revoked' || reason === 'budget_exceeded')
      continue
    }
    positive(order.attempts)
    const delivery = deliveries.get(id)
    check(
      status === 'committed' &&
        reason === '' &&
        delivery &&
        lineFields.every((k) => delivery[k] === order[k]),
    )
    deliveries.delete(id)
    spent += cents
    check(spent <= cap && Number.isSafeInteger(spent))
  }
  check(
    deliveries.size === 0 &&
      spent > 0 &&
      audit.committed_cents === spent &&
      audit.available_cents === cap - spent,
  )
  check(exchange.delivered_cents === spent && audit.delivered_cents === spent)
  check(
    canonical(reconciliation) ===
      canonical({
        pool,
        status: 'balanced',
        cap_cents: cap,
        committed_cents: spent,
        reserved_cents: 0,
        available_cents: cap - spent,
        delivered_cents: spent,
        unacknowledged_cents: 0,
        difference_cents: 0,
        exceptions: [],
      }),
  )
  return { spent, count: tickets.size, pool }
}

async function closeout(
  bundle: Data,
  key: string,
  signer: string,
  auditor: string,
): Promise<Verdict> {
  exact(bundle, ['kind', 'audit', 'public_key', 'signature'])
  const { audit, kind } = bundle
  check(kind === 'santashield-closeout-v1')
  exact(audit, auditFields)
  check(audit.kind === 'santashield-budget-audit-v1' && audit.public_key === auditor)
  utc(audit.at)
  positive(audit.processes)
  const { signature: auditSignature, ...payload } = audit
  signature(auditSignature)
  const [approved, hash] = await Promise.all([
    approval(audit.manifest, key),
    digest(audit.manifest),
    signed({ public_key: auditor, signature: auditSignature, payload }, auditor),
    signed({ ...bundle, payload: { kind, audit } }, signer),
  ])
  check(audit.scope === hash)
  const { spent, count, pool } = reconcile(audit, approved.budget_cents)
  return {
    title: 'Closeout verified',
    description:
      'All three signatures match. The ledger and exchange agree on every delivery and both record revocation.',
    facts: [
      ['Pool', pool],
      ['Receipts', String(count)],
      ['Delivered', amount(spent)],
      ['Unspent at close', amount(approved.budget_cents - spent)],
    ],
  }
}

async function proof(bundle: Data, key: string, witness: string): Promise<Verdict> {
  check(await checkBundle(bundle, witness, key))
  const p = bundle.payload
  object(p)
  object(p.manifest)
  check(p.manifest.public_key === key)
  signature(p.manifest.signature)
  check(text(p.publisher_id) && text(p.status))
  object(p.current)
  positive(p.current.budget_cents)
  return {
    title: 'Publisher proof verified',
    description:
      'The signed approval, witness signature and full sequence of recorded changes agree. A verified proof can document a paused launch.',
    facts: [
      ['Publisher', p.publisher_id],
      ['Recorded events', String(p.event_count)],
      ['Recorded state', p.status],
      ['Saved budget', amount(p.current.budget_cents)],
    ],
  }
}

export async function verifyReceipt(file: Blob, kind: Kind, pins: Pins): Promise<Verdict> {
  const approval = pin(pins.approval)
  const signer = pin(pins.signer)
  const auditor = kind === 'closeout' ? pin(pins.auditor) : undefined
  check(approval !== signer && auditor !== approval && auditor !== signer)
  check(file instanceof Blob && file.size > 0 && file.size <= limits[kind])
  const bytes = await file.arrayBuffer()
  check(bytes.byteLength === file.size)
  const bundle = decode(bytes)
  check(bundle.public_key === signer)
  signature(bundle.signature)
  if (kind === 'activation') return activation(bundle, approval, signer)
  if (kind === 'proof') return proof(bundle, approval, signer)
  check(kind === 'closeout' && auditor)
  return closeout(bundle, approval, signer, auditor)
}
