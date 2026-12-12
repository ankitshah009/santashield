import { createHash, randomBytes, timingSafeEqual } from 'node:crypto'
import { cleanBudgetRow } from './budget-import.ts'
import { viewReleases, type ReleaseBook } from './release-engine.ts'
import type {
  Approval,
  BudgetRow,
  Campaign,
  Check,
  CheckRow,
  Plan,
  Workspace,
} from './register-types'

// Only pass a Register to private storage. Browser responses must go through
// viewRegister or viewApproval. Link holders get one campaign, never its peers.
export type Register = Omit<Workspace, 'releases'> & {
  links: Record<string, string>
  book?: ReleaseBook
}

export class RegisterError extends Error {
  readonly status: number

  constructor(message: string, status = 400) {
    super(message)
    this.name = 'RegisterError'
    this.status = status
  }
}

const rowKeys = ['accountId', 'campaignId', 'name', 'currency', 'basis', 'cents']
const day = 86400000
const maxBytes = 3 * 1024 * 1024
const newId = () => randomBytes(16).toString('hex')
const newToken = () => randomBytes(32).toString('base64url')
const iso = (time: number) => new Date(time).toISOString()
const unavailable = () =>
  new RegisterError('This approval link is unavailable or has expired.', 404)
const identity = (row: BudgetRow) => row.accountId + ':' + row.campaignId
// Even an accidental edit to a stored request invalidates the outstanding
// link. Field order here is independent of the storage JSON serializer.
const linkHash = (campaign: Campaign, token: string) =>
  createHash('sha256')
    .update('SantaShield budget approval v1\0')
    .update(
      JSON.stringify([
        campaign.id,
        campaign.accountId,
        campaign.campaignId,
        campaign.name,
        campaign.client,
        campaign.currency,
        campaign.basis,
        campaign.cents,
        campaign.validThrough,
        campaign.createdAt,
        campaign.linkIssuedAt,
        campaign.linkExpiresAt,
        token,
      ]),
    )
    .digest()

function exact(value: unknown, keys: string[]): asserts value is Record<string, unknown> {
  if (
    !value ||
    typeof value !== 'object' ||
    Array.isArray(value) ||
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  ) {
    throw new RegisterError('Check the submitted fields and try again.')
  }
}

function label(value: unknown, field: string, note = false): string {
  const limit = note ? 500 : 100
  if (typeof value !== 'string') throw new RegisterError('Check the ' + field + '.')
  const trimmed = value.trim()
  if (
    (!note && !trimmed) ||
    [...trimmed].length > limit ||
    /[\p{Cc}\p{Cs}\p{Cf}\p{Zl}\p{Zp}]/u.test(note ? trimmed.replaceAll(/\r?\n/g, '') : trimmed) ||
    /^[=+@-]/u.test(trimmed.normalize('NFKC').trimStart())
  ) {
    throw new RegisterError('Use plain text up to ' + limit + ' characters for the ' + field + '.')
  }
  return trimmed
}

// Inclusive through the named UTC calendar day. Date.parse silently carries
// some invalid days into the next month, so also compare the round-tripped date.
function deadline(value: unknown): number {
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const start = Date.parse(value + 'T00:00:00Z')
    if (Number.isFinite(start) && iso(start).slice(0, 10) === value) return start + day
  }
  throw new RegisterError('Choose a valid approval end date.')
}

function budget(raw: unknown): BudgetRow {
  exact(raw, rowKeys)
  try {
    return cleanBudgetRow(raw as BudgetRow)
  } catch {
    throw new RegisterError(
      'Check the account, campaign, name, currency, budget period and amount.',
    )
  }
}

function plan(input: unknown, now: number): Plan {
  exact(input, [...rowKeys, 'client', 'validThrough'])
  const { client, validThrough, ...row } = input
  if (typeof validThrough !== 'string' || deadline(validThrough) <= now)
    throw new RegisterError('Choose today or a future approval end date in UTC.')
  return { ...budget(row), client: label(client, 'client name'), validThrough }
}

function current(campaign: Campaign, now: number): Campaign {
  if (
    (campaign.status === 'pending' || campaign.status === 'approved') &&
    deadline(campaign.validThrough) <= now
  )
    return { ...campaign, status: 'expired' }
  return campaign
}

function active(campaign: Campaign) {
  return campaign.status === 'approved' || campaign.status === 'pending'
}

function linkExpiry(campaign: Plan, now: number) {
  return iso(Math.min(now + day * 7, deadline(campaign.validThrough)))
}

// Store the exact comparison as it appeared at upload time. Later approvals,
// revocations and expirations cannot change older reports. Retain the newest
// 30 reports within 3 MiB including campaign history. The release book has its
// own 768 KiB allowance so settlements never remove their source comparison.
function boundedHistory(r: Register, latest?: Check): Check[] {
  const checks: Check[] = []
  const { name, campaigns, links } = r
  let bytes = Buffer.byteLength(JSON.stringify({ name, campaigns, checks, links }))
  if (bytes > maxBytes) throw new RegisterError('This workspace is full.', 413)
  const candidates = latest ? [latest, ...r.checks] : r.checks
  for (const report of candidates.slice(0, 30)) {
    bytes += Buffer.byteLength(JSON.stringify(report)) + (checks.length ? 1 : 0)
    if (bytes > maxBytes) break
    checks.push(report)
  }
  if (latest && !checks.length)
    throw new RegisterError('Upload a smaller export for this workspace.', 413)
  return checks
}

export function newRegister(name: string): Register {
  return { name: label(name, 'workspace name'), campaigns: [], checks: [], links: {} }
}

// Release calculations never need the approval link hashes. This projection
// intentionally excludes credentials and cached browser views.
export function releaseInputs({ name, campaigns, checks, book }: Register) {
  return { name, campaigns, checks, book }
}

export function viewRegister(r: Register): Workspace {
  const now = Date.now()
  const releases = r.book ? viewReleases(releaseInputs(r)) : undefined
  return structuredClone({
    name: r.name,
    campaigns: r.campaigns.map((c) => current(c, now)),
    checks: r.checks,
    ...(releases && { releases }),
  })
}

export function addCampaign(r: Register, input: unknown): { campaign: Campaign; token: string } {
  const now = Date.now()
  const details = plan(input, now)
  if (r.campaigns.length >= 100)
    throw new RegisterError('This workspace already has 100 campaigns.', 409)
  for (const item of r.campaigns) {
    if (!active(current(item, now)) || item.accountId !== details.accountId) continue
    if (identity(item) === identity(details)) {
      throw new RegisterError(
        'Revoke the existing request or approval for this campaign first.',
        409,
      )
    }
    if (item.currency !== details.currency)
      throw new RegisterError('Use the same currency for every campaign in the account.', 409)
  }
  const id = newId()
  const token = newToken()
  const campaign: Campaign = {
    ...details,
    id,
    status: 'pending',
    createdAt: iso(now),
    linkIssuedAt: iso(now),
    linkExpiresAt: linkExpiry(details, now),
  }
  r.links[id] = linkHash(campaign, token).toString('hex')
  r.campaigns.unshift(campaign)
  r.checks = boundedHistory(r)
  return { campaign: structuredClone(campaign), token }
}

function pending(r: Register, id: string, token: string, now: number): Campaign {
  if (
    typeof id !== 'string' ||
    !/^[a-f0-9]{32}$/.test(id) ||
    typeof token !== 'string' ||
    !/^[A-Za-z0-9_-]{43}$/.test(token)
  )
    throw unavailable()
  const stored = r.links[id]
  const item = r.campaigns.find((c) => c.id === id)
  if (
    !stored ||
    !item ||
    item.decision ||
    item.revokedAt ||
    !/^[a-f0-9]{64}$/.test(stored) ||
    !timingSafeEqual(linkHash(item, token), Buffer.from(stored, 'hex'))
  )
    throw unavailable()
  if (
    current(item, now).status !== 'pending' ||
    !(Date.parse(item.linkIssuedAt) <= now && now < Date.parse(item.linkExpiresAt))
  )
    throw unavailable()
  return item
}

export function viewApproval(r: Register, id: string, token: string): Approval {
  return { workspace: r.name, campaign: structuredClone(pending(r, id, token, Date.now())) }
}

export function decide(r: Register, id: string, token: string, input: unknown): void {
  const now = Date.now()
  const campaign = pending(r, id, token, now)
  exact(input, ['result', 'by', 'note'])
  const { result, by, note } = input
  if (result !== 'approved' && result !== 'declined')
    throw new RegisterError('Choose approve or decline.')
  const decision = {
    result,
    by: label(by, 'reviewer name'),
    note: label(note, 'note', true),
    at: iso(now),
  } as const
  campaign.decision = decision
  campaign.status = result
  delete r.links[id]
  r.checks = boundedHistory(r)
}

export function revoke(r: Register, id: string): void {
  const now = Date.now()
  const campaign = r.campaigns.find((c) => c.id === id)
  if (!campaign || !active(current(campaign, now)))
    throw new RegisterError('Only a pending request or current approval can be revoked.', 409)
  campaign.status = 'revoked'
  campaign.revokedAt = iso(now)
  delete r.links[id]
  r.checks = boundedHistory(r)
}

export function reissue(r: Register, id: string): string {
  const now = Date.now()
  const campaign = r.campaigns.find((c) => c.id === id)
  if (!campaign || current(campaign, now).status !== 'pending')
    throw new RegisterError('Only a pending request can receive a replacement link.', 409)
  const token = newToken()
  campaign.linkIssuedAt = iso(now)
  campaign.linkExpiresAt = linkExpiry(campaign, now)
  r.links[id] = linkHash(campaign, token).toString('hex')
  return token
}

function differences(plan: Campaign, actual: BudgetRow, now: number): string[] {
  const reasons: string[] = []
  if (plan.status === 'approved') {
    const decision = plan.decision
    const at = Date.parse(decision?.at ?? '')
    if (
      plan.revokedAt ||
      decision?.result !== 'approved' ||
      typeof decision.by !== 'string' ||
      !decision.by.trim() ||
      !(at >= Date.parse(plan.linkIssuedAt) && at < Date.parse(plan.linkExpiresAt) && at <= now)
    )
      reasons.push('No valid approval decision')
  } else {
    reasons.push(
      {
        pending: 'Awaiting approval',
        declined: 'Budget declined',
        revoked: 'Approval revoked',
        expired: 'Approval expired',
      }[plan.status] ?? 'No current approval',
    )
  }
  if (plan.currency !== actual.currency) reasons.push('Currency changed')
  if (plan.basis !== actual.basis) reasons.push('Budget period changed')
  if (plan.cents !== actual.cents) {
    if (plan.currency !== actual.currency || plan.basis !== actual.basis)
      reasons.push('Amount changed')
    else reasons.push(actual.cents > plan.cents ? 'Above budget' : 'Below budget')
  }
  return reasons
}

export function reconcile(r: Register, rows: BudgetRow[], digest: string): Check {
  if (!Array.isArray(rows) || !rows.length || rows.length > 200)
    throw new RegisterError('Upload an export with 1 to 200 campaigns.')
  if (typeof digest !== 'string' || !/^[0-9a-f]{64}$/.test(digest))
    throw new RegisterError('The upload fingerprint is invalid.')
  const now = Date.now()
  const imported = Array.from(rows, budget)
  const campaigns = r.campaigns.map((c) => current(c, now))
  const seen = new Map<string, number>()
  const currencies = new Map<string, Set<string>>()
  for (const actual of imported) {
    const key = identity(actual)
    seen.set(key, (seen.get(key) ?? 0) + 1)
    const account = currencies.get(actual.accountId) ?? new Set<string>()
    account.add(actual.currency)
    currencies.set(actual.accountId, account)
  }
  const results: CheckRow[] = imported.map((actual) => {
    const key = identity(actual)
    const history = campaigns.filter((c) => identity(c) === key)
    const live = history.filter(active)
    const plan = live.length > 1 ? null : (live[0] ?? history[0] ?? null)
    const reasons = plan
      ? differences(plan, actual, now)
      : [live.length > 1 ? 'Multiple current approvals' : 'No matching campaign']
    if (seen.get(key)! > 1) reasons.unshift('Duplicate campaign in export')
    if (currencies.get(actual.accountId)!.size > 1)
      reasons.unshift('Conflicting account currencies')
    return { plan, actual, reasons }
  })
  for (const plan of campaigns) {
    if (plan.status === 'approved' && !seen.has(identity(plan))) {
      results.push({ plan, actual: null, reasons: ['Missing from export'] })
    }
  }
  const report: Check = { id: newId(), at: iso(now), digest, rows: structuredClone(results) }
  r.checks = boundedHistory(r, report)
  return structuredClone(report)
}
