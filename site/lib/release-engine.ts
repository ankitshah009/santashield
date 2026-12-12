import { createHash } from 'node:crypto'
import { canonical } from './proof.ts'
import {
  ReleaseError,
  cents,
  currentHold,
  ensure,
  freshness,
  genesis,
  iso,
  maxReservations,
  normalize,
  plain,
  replay,
  shaPattern,
  timestamp,
  totals,
  validate,
  verifySnapshot,
  type Evidence,
  type ReleaseBook,
} from './release-replay.ts'
import type { Campaign, Check, Workspace } from './register-types'
import type { ReleaseAction, ReleasePolicy, ReleaseView } from './release-types'

export { ReleaseError, type ReleaseBook }
type Register = Workspace & { book?: ReleaseBook }
const digest = (input: string) => createHash('sha256').update(input).digest('hex')

function checkApproval(campaign: Campaign, check: Check, now: number) {
  const checked = timestamp(check.at)
  const decision = campaign.decision
  const approved = timestamp(decision?.at)
  const end = timestamp(campaign.validThrough + 'T00:00:00.000Z') + 86_400_000
  ensure(
    checked <= now && now - checked <= freshness,
    'Compare a fresh export before releasing funds. Checks are valid for 15 minutes.',
  )
  ensure(
    campaign.status === 'approved' &&
      !campaign.revokedAt &&
      decision?.result === 'approved' &&
      plain(decision.by, 100) &&
      timestamp(campaign.createdAt) <= timestamp(campaign.linkIssuedAt) &&
      timestamp(campaign.linkIssuedAt) <= approved &&
      approved < timestamp(campaign.linkExpiresAt) &&
      approved <= checked &&
      now < end,
    'This approval is no longer valid. Request a new decision.',
  )
  ensure(
    campaign.basis === 'lifetime' && cents(campaign.cents),
    'Only approved lifetime budgets can be released.',
  )
  const same = (row: { accountId: string; campaignId: string }) =>
    row.accountId === campaign.accountId && row.campaignId === campaign.campaignId
  const entries = check.rows.filter(
    (row) =>
      row.plan?.id === campaign.id ||
      (row.plan && same(row.plan)) ||
      (row.actual && same(row.actual)),
  )
  const entry = entries[0]
  const actual = entry?.actual
  ensure(
    entries.length === 1 &&
      entry.reasons.length === 0 &&
      entry.plan &&
      canonical(entry.plan) === canonical(campaign) &&
      actual &&
      same(actual) &&
      actual.currency === campaign.currency &&
      actual.basis === campaign.basis &&
      actual.cents === campaign.cents,
    'The latest export must match the approved campaign exactly.',
  )
}

function proofFor(
  r: Register,
  policy: ReleasePolicy,
  campaignId: string,
  checkId: string,
  now: number,
): Evidence {
  const campaign = r.campaigns.find((c) => c.id === campaignId)
  ensure(campaign, 'Choose a current campaign.')
  ensure(
    normalize(campaign.client) === policy.client && campaign.currency === policy.currency,
    'Client and currency must match the lifetime limit.',
  )
  const check = r.checks[0]
  ensure(check && check.id === checkId, 'Compare the campaign against the latest export.')
  checkApproval(campaign, check, now)
  return {
    accountId: campaign.accountId,
    platformCampaignId: campaign.campaignId,
    client: policy.client,
    currency: campaign.currency,
    basis: 'lifetime',
    name: campaign.name,
    cents: campaign.cents,
    approvedAt: campaign.decision!.at,
    validThrough: campaign.validThrough,
    checkedAt: check.at,
    digest: check.digest,
  }
}

export function applyRelease(r: Register, input: ReleaseAction): void {
  const action = validate(input)
  const now = Date.now()
  const prior = r.book?.events ?? []
  const state = r.book && replay(r.book, now, digest)
  const retried = state?.requests.get(action.requestId)
  if (retried) {
    ensure(
      retried === canonical(action),
      'This request ID was already used for a different action.',
    )
    return
  }
  let evidence: Evidence | undefined
  if (action.action === 'setLimit') {
    ensure(!state, 'The lifetime limit is already fixed.')
  } else {
    ensure(state, 'Set the client lifetime limit before reserving funds.')
    if (action.action === 'reserve') {
      evidence = proofFor(r, state.policy, action.campaignId, action.checkId, now)
    }
    if (action.action === 'dispatch') {
      const hold = state.holds.get(action.reservationId)
      ensure(hold?.status === 'reserved', 'This reservation has expired or already changed.')
      const fresh = proofFor(r, state.policy, hold.campaignId, hold.checkId, now)
      ensure(
        canonical(fresh) === canonical(state.evidence.get(hold.id)),
        'The approved campaign changed. Cancel this reservation.',
      )
    }
  }
  const entry = {
    ...action,
    index: prior.length + 1,
    previous: prior.at(-1)?.hash ?? genesis,
    at: iso(now),
    ...(evidence ? { evidence } : {}),
  }
  const next = { events: [...prior, { ...entry, hash: digest(canonical(entry)) }] }
  replay(next, now, digest)
  r.book = next
}

export function viewReleases(r: Register): ReleaseView | undefined {
  if (!r.book) return undefined
  const now = Date.now()
  const state = replay(r.book, now, digest)
  const eligible: string[] = []
  const blocked: Record<string, string> = {}
  for (const campaign of r.campaigns) {
    try {
      const evidence = proofFor(r, state.policy, campaign.id, r.checks[0]?.id, now)
      const hold = currentHold(state, evidence)
      if (hold) {
        if (hold.status === 'reserved' && hold.campaignId === campaign.id) {
          ensure(
            hold.checkId === r.checks[0].id &&
              canonical(evidence) === canonical(state.evidence.get(hold.id)),
            'A newer export replaced this reservation. Cancel it and reserve again.',
          )
          continue
        }
        throw new ReleaseError('Already reserved or committed for this campaign.', 409)
      }
      ensure(state.holds.size < maxReservations, 'This flight has reached 100 reservations.')
      eligible.push(campaign.id)
    } catch (error) {
      if (!(error instanceof ReleaseError)) throw error
      blocked[campaign.id] = error.message
    }
  }
  return {
    policy: state.policy,
    ...totals(state),
    reservations: [...state.holds.values()].reverse(),
    eligible,
    blocked,
    tip: r.book.events.at(-1)!.hash,
    eventCount: r.book.events.length,
  }
}

export function auditPayload(r: Register, workspaceId: string): Record<string, unknown> {
  ensure(r.book, 'Set the client lifetime limit before exporting a release audit.')
  ensure(
    typeof workspaceId === 'string' && shaPattern.test(workspaceId),
    'Invalid workspace ID.',
    400,
  )
  const now = Date.now()
  const state = replay(r.book, now, digest)
  const workspaceHash = createHash('sha256')
    .update('SantaShield release workspace v1\0' + workspaceId)
    .digest('hex')
  return {
    kind: 'santashield-release-v1',
    workspaceHash,
    at: iso(now),
    events: structuredClone(r.book.events),
    tip: r.book.events.at(-1)!.hash,
    ...totals(state),
  }
}

export function assertAuditPayload(payload: Record<string, unknown>): void {
  verifySnapshot(payload, digest)
}
