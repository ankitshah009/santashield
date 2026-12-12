import { budgetCurrencies } from './budget-import.ts'
import { canonical, sha256 } from './proof.ts'
import type { ReleaseAction, ReleasePolicy, ReleaseView, Reservation } from './release-types'

export type Evidence = {
  accountId: string
  platformCampaignId: string
  client: string
  currency: string
  basis: 'lifetime'
  name: string
  cents: number
  approvedAt: string
  validThrough: string
  checkedAt: string
  digest: string
}
type ReleaseEvent = ReleaseAction & {
  index: number
  previous: string
  at: string
  hash: string
  evidence?: Evidence
}
export type ReleaseBook = { events: ReleaseEvent[] }
type Totals = Pick<
  ReleaseView,
  'reservedCents' | 'uncertainCents' | 'confirmedCents' | 'remainingCents'
>
type Projection = {
  policy: ReleasePolicy
  requests: Map<string, string>
  holds: Map<string, Reservation>
  evidence: Map<string, Evidence>
  campaigns: Map<string, string>
  checks: Map<string, { checkedAt: string; digest: string }>
  latestCheck?: string
}

// Only a reservation can time out. Once the buyer begins a manual launch,
// no clock, import or revocation can prove money was never committed.
const encoder = new TextEncoder()
type Digest = (input: string) => string | undefined
const minute = 60_000
const holdTime = 10 * minute
export const freshness = 15 * minute
export const genesis = '0'.repeat(64)
export const maxReservations = 100
const maxBytes = 768 * 1024
const invalid = 'The saved release history is inconsistent.'
const idPattern = /^[a-f0-9]{32}$/
export const shaPattern = /^[a-f0-9]{64}$/
export const iso = (time: number) => new Date(time).toISOString()

export class ReleaseError extends Error {
  readonly status: number

  constructor(message: string, status = 400) {
    super(message)
    this.name = 'ReleaseError'
    this.status = status
  }
}

export function ensure(value: unknown, message: string, status = 409): asserts value {
  if (!value) throw new ReleaseError(message, status)
}

function exact(value: unknown, keys: string[]): asserts value is Record<string, unknown> {
  ensure(
    value !== null &&
      typeof value === 'object' &&
      !Array.isArray(value) &&
      Object.keys(value).length === keys.length &&
      keys.every((key) => Object.hasOwn(value, key)),
    'Check the submitted release fields.',
    400,
  )
}

export function cents(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}

export function plain(value: unknown, limit: number): value is string {
  return (
    typeof value === 'string' &&
    value.trim().length > 0 &&
    [...value].length <= limit &&
    !/[\p{C}\p{Zl}\p{Zp}]/u.test(value) &&
    !/^[=+@-]/.test(value.normalize('NFKC').trimStart())
  )
}

export function timestamp(value: unknown): number {
  if (typeof value !== 'string' || !/^(?!0000)\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(value))
    return NaN
  const time = Date.parse(value)
  return Number.isSafeInteger(time) && iso(time) === value ? time : NaN
}

const keys: Record<ReleaseAction['action'], string[]> = {
  setLimit: ['client', 'currency', 'limitCents'],
  reserve: ['campaignId', 'checkId'],
  dispatch: ['reservationId'],
  cancel: ['reservationId'],
  settle: ['reservationId', 'outcome', 'reference'],
}

function id(value: unknown): value is string {
  return typeof value === 'string' && idPattern.test(value)
}

export function normalize(client: string) {
  return client.normalize('NFC').trim().replace(/\s+/gu, ' ')
}

export function validate(input: ReleaseAction): ReleaseAction {
  ensure(
    input && typeof input.action === 'string' && Object.hasOwn(keys, input.action),
    'Choose a release action.',
    400,
  )
  exact(input, ['action', 'requestId', ...keys[input.action]])
  ensure(id(input.requestId), 'Use a valid request ID.', 400)
  if (input.action === 'setLimit') {
    ensure(
      plain(input.client, 100) &&
        cents(input.limitCents) &&
        budgetCurrencies.some((code) => code === input.currency),
      'Enter a client, a supported currency and a positive lifetime limit in cents.',
      400,
    )
    return { ...input, client: normalize(input.client) }
  }
  if (input.action === 'reserve') {
    ensure(id(input.campaignId) && id(input.checkId), 'Choose an approval and export check.', 400)
  } else {
    ensure(id(input.reservationId), 'Choose a saved reservation.', 400)
    if (input.action === 'settle') {
      ensure(
        (input.outcome === 'confirmed' || input.outcome === 'failed') &&
          plain(input.reference, 160),
        'Record the outcome and a reference of up to 160 characters.',
        400,
      )
      return { ...input, reference: input.reference.trim() }
    }
  }
  return { ...input }
}

function validateEvidence(
  value: unknown,
  policy: ReleasePolicy,
  at: number,
): asserts value is Evidence {
  exact(value, [
    'accountId',
    'platformCampaignId',
    'client',
    'currency',
    'basis',
    'name',
    'cents',
    'approvedAt',
    'validThrough',
    'checkedAt',
    'digest',
  ])
  const externalId = (raw: unknown) =>
    typeof raw === 'string' && /^\d{1,40}$/.test(raw) && !/^0+$/.test(raw)
  ensure(
    externalId(value.accountId) &&
      externalId(value.platformCampaignId) &&
      value.client === policy.client &&
      value.currency === policy.currency &&
      value.basis === 'lifetime' &&
      plain(value.name, 200) &&
      value.name.trim() === value.name &&
      cents(value.cents) &&
      typeof value.digest === 'string' &&
      shaPattern.test(value.digest) &&
      typeof value.validThrough === 'string' &&
      /^\d{4}-\d\d-\d\d$/.test(value.validThrough),
    invalid,
  )
  const checked = timestamp(value.checkedAt)
  ensure(
    timestamp(value.approvedAt) <= checked &&
      checked <= at &&
      at - checked <= freshness &&
      at < timestamp(value.validThrough + 'T00:00:00.000Z') + 86_400_000,
    'This approval or export has expired. Compare a fresh export.',
  )
}

function expire(state: Projection, now: number) {
  for (const hold of state.holds.values()) {
    if (hold.status === 'reserved' && now >= Date.parse(hold.expiresAt)) hold.status = 'expired'
  }
}

export function totals(state: Projection): Totals {
  const out = {
    reservedCents: 0,
    uncertainCents: 0,
    confirmedCents: 0,
    remainingCents: state.policy.limitCents,
  }
  for (const { status, cents } of state.holds.values()) {
    if (status === 'reserved') out.reservedCents += cents
    else if (status === 'uncertain') out.uncertainCents += cents
    else if (status === 'confirmed') out.confirmedCents += cents
    else continue
    out.remainingCents -= cents
    ensure(out.remainingCents >= 0, invalid)
  }
  return out
}

export function currentHold(state: Projection, proof: Evidence) {
  return [...state.holds.values()].find(
    (hold) =>
      hold.accountId === proof.accountId &&
      hold.platformCampaignId === proof.platformCampaignId &&
      (hold.status === 'reserved' || hold.status === 'uncertain' || hold.status === 'confirmed'),
  )
}

function reserve(
  state: Projection,
  action: Extract<ReleaseAction, { action: 'reserve' }>,
  evidence: unknown,
  now: number,
) {
  // One admitted reservation can create at most two more events. The bound
  // is enforced here, so a full register still allows all open items to settle.
  ensure(state.holds.size < maxReservations, 'This flight has reached 100 reservations.')
  validateEvidence(evidence, state.policy, now)
  const { checkedAt, digest, ...scope } = evidence
  const stamp = canonical(scope)
  const previous = state.campaigns.get(action.campaignId)
  ensure(!previous || previous === stamp, invalid)
  const check = state.checks.get(action.checkId)
  if (check) {
    ensure(
      state.latestCheck === action.checkId &&
        check.digest === digest &&
        check.checkedAt === checkedAt,
      invalid,
    )
  } else if (state.latestCheck) {
    ensure(checkedAt >= state.checks.get(state.latestCheck)!.checkedAt, invalid)
  }
  ensure(
    !currentHold(state, evidence),
    'This campaign already has a reservation or recorded launch.',
  )
  ensure(
    evidence.cents <= totals(state).remainingCents,
    'This campaign exceeds the remaining lifetime budget.',
  )
  state.campaigns.set(action.campaignId, stamp)
  state.checks.set(action.checkId, { checkedAt, digest })
  state.latestCheck = action.checkId
  state.evidence.set(action.requestId, evidence)
  state.holds.set(action.requestId, {
    id: action.requestId,
    campaignId: action.campaignId,
    checkId: action.checkId,
    accountId: evidence.accountId,
    platformCampaignId: evidence.platformCampaignId,
    name: evidence.name,
    cents: evidence.cents,
    reservedAt: iso(now),
    expiresAt: iso(now + holdTime),
    status: 'reserved',
  })
}

function transition(state: Projection, action: ReleaseAction, evidence: unknown, now: number) {
  if (action.action === 'setLimit')
    throw new ReleaseError('The lifetime limit is already fixed.', 409)
  if (action.action === 'reserve') return reserve(state, action, evidence, now)
  const hold = state.holds.get(action.reservationId)
  ensure(hold, 'This reservation is unavailable.')
  if (action.action === 'settle') {
    ensure(hold.status === 'uncertain', 'Only a launch awaiting confirmation can be settled.')
    hold.status = action.outcome
    hold.reference = action.reference
    hold.resolvedAt = iso(now)
    return
  }
  ensure(hold.status === 'reserved', 'This reservation has expired or already changed.')
  if (action.action === 'cancel') {
    hold.status = 'cancelled'
    hold.resolvedAt = iso(now)
    return
  }
  ensure(state.latestCheck === hold.checkId, 'A newer export replaced this check.')
  validateEvidence(state.evidence.get(hold.id), state.policy, now)
  hold.status = 'uncertain'
  hold.dispatchedAt = iso(now)
}

function checkSize(book: ReleaseBook) {
  exact(book, ['events'])
  ensure(
    Array.isArray(book.events) &&
      book.events.length >= 1 &&
      book.events.length <= 1 + 3 * maxReservations &&
      encoder.encode(JSON.stringify(book)).length <= maxBytes,
    invalid,
  )
}

// The append-only events are the only stored source of balances. Rebuild them
// in order, expiring holds at each event, then at the requested snapshot time.
export function replay(book: ReleaseBook, now: number, digest: Digest): Projection {
  checkSize(book)
  let state: Projection | undefined
  let previous = genesis
  let last = -Infinity
  for (const [i, event] of book.events.entries()) {
    ensure(event && event.index === i + 1 && event.previous === previous, invalid)
    const { index, previous: parent, at, hash: checksum, evidence, ...input } = event
    const action = validate(input)
    const time = timestamp(at)
    ensure(Number.isFinite(time) && time >= last && time <= now, invalid)
    ensure((action.action === 'reserve') === Object.hasOwn(event, 'evidence'), invalid)
    const entry = {
      ...action,
      index,
      previous: parent,
      at,
      ...(action.action === 'reserve' ? { evidence } : {}),
    }
    ensure(
      typeof checksum === 'string' &&
        shaPattern.test(checksum) &&
        checksum === digest(canonical(entry)) &&
        canonical(input) === canonical(action),
      invalid,
    )
    if (!state) {
      ensure(action.action === 'setLimit', invalid)
      const { client, currency, limitCents } = action
      state = {
        policy: { client, currency, limitCents },
        requests: new Map(),
        holds: new Map(),
        evidence: new Map(),
        campaigns: new Map(),
        checks: new Map(),
      }
    } else {
      expire(state, time)
      transition(state, action, evidence, time)
    }
    ensure(!state.requests.has(action.requestId), invalid)
    state.requests.set(action.requestId, canonical(action))
    last = time
    previous = checksum
  }
  ensure(state, invalid)
  expire(state, now)
  return state
}

export function verifySnapshot(payload: Record<string, unknown>, digest: Digest): ReleaseView {
  exact(payload, [
    'kind',
    'workspaceHash',
    'at',
    'events',
    'tip',
    'reservedCents',
    'uncertainCents',
    'confirmedCents',
    'remainingCents',
  ])
  ensure(
    payload.kind === 'santashield-release-v1' &&
      typeof payload.workspaceHash === 'string' &&
      shaPattern.test(payload.workspaceHash),
    invalid,
  )
  const at = timestamp(payload.at)
  const events = payload.events as ReleaseEvent[]
  const state = replay({ events }, at, digest)
  ensure(payload.tip === events.at(-1)!.hash, invalid)
  const balances = totals(state)
  for (const [key, amount] of Object.entries(balances)) ensure(payload[key] === amount, invalid)
  return {
    policy: state.policy,
    ...balances,
    reservations: [...state.holds.values()].reverse(),
    eligible: [],
    blocked: {},
    tip: events.at(-1)!.hash,
    eventCount: events.length,
  }
}

// The signature and trust pin belong to the envelope verifier. Replay only
// describes the signed point in time. Current approval eligibility requires
// the private register and is intentionally absent from a downloaded report.
export async function replayAudit(payload: Record<string, unknown>): Promise<ReleaseView> {
  // Freeze the inputs across Web Crypto's asynchronous boundary. Bound work
  // before hashing, then run exactly the same reducer as the server.
  const snapshot = structuredClone(payload)
  ensure(snapshot && typeof snapshot === 'object', invalid)
  const book = { events: snapshot.events } as ReleaseBook
  checkSize(book)
  const hashes = new Map<string, string>()
  await Promise.all(
    book.events.map(async (event) => {
      ensure(event && typeof event === 'object' && !Array.isArray(event), invalid)
      const { hash, ...entry } = event
      ensure(typeof hash === 'string' && shaPattern.test(hash), invalid)
      const encoded = canonical(entry)
      hashes.set(encoded, await sha256(encoder.encode(encoded).buffer))
    }),
  )
  return verifySnapshot(snapshot, (input) => hashes.get(input))
}
