import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { availableParallelism } from 'node:os'
import { describe, it, mock } from 'node:test'
import { canonical } from '../lib/proof.ts'
import { replayAudit, ReleaseError as BrowserReleaseError } from '../lib/release-replay.ts'
import {
  addCampaign,
  decide,
  newRegister,
  reconcile,
  revoke,
  viewRegister,
} from '../lib/register-engine.ts'
import {
  applyRelease,
  assertAuditPayload,
  auditPayload,
  ReleaseError,
  viewReleases,
} from '../lib/release-engine.ts'

const id = () => randomBytes(16).toString('hex')
const digest = () => randomBytes(32).toString('hex')
const workspaceId = digest()
const client = 'Café North'
const base = {
  accountId: '7932112345',
  campaignId: '134790321456790112',
  currency: 'USD',
  name: 'Summer launch',
  basis: 'lifetime',
  cents: 300_000,
}
const cap = { action: 'setLimit', client, currency: 'USD', limitCents: 500_000 }
const minute = 60_000
const status = (code) => (error) => error instanceof ReleaseError && error.status === code
const command = (r, input) => {
  const action = { requestId: id(), ...input }
  applyRelease(r, action)
  return action
}
const hold = (r, campaignId) =>
  command(r, { action: 'reserve', campaignId, checkId: r.checks[0].id })
const dispatch = (r, reservationId) => command(r, { action: 'dispatch', reservationId })
const cancel = (r, reservationId) => command(r, { action: 'cancel', reservationId })
const settle = (r, reservationId, outcome = 'confirmed', reference = 'Network receipt 001') =>
  command(r, { action: 'settle', reservationId, outcome, reference })

// Keep time changes local to a synchronous operation, never across an await.
function at(time, run) {
  const clock = mock.method(Date, 'now', () => time)
  try {
    return run()
  } finally {
    clock.mock.restore()
  }
}
function approval(r, row, extra = {}) {
  const validThrough = new Date(Date.now() + 86400000).toISOString().slice(0, 10)
  const request = addCampaign(r, { ...row, client, validThrough, ...extra })
  decide(r, request.campaign.id, request.token, {
    result: 'approved',
    by: 'Buyer',
    note: 'For this launch',
  })
  return request.campaign.id
}
function fixture(options = {}) {
  const r = newRegister('Agency workspace')
  const rows = [
    base,
    { ...base, campaignId: '31', cents: 200000 },
    { ...base, campaignId: '32', cents: 300001 },
  ]
  const [a, b, c] = rows.map((row) => approval(r, row))
  const check = reconcile(r, rows, digest())
  const limit = command(r, { ...cap, ...options })
  return { r, rows, a, b, c, check, limit }
}
function balance(r, reserved, uncertain, confirmed, remaining) {
  const view = viewReleases(r)
  assert.deepEqual(
    [view.reservedCents, view.uncertainCents, view.confirmedCents, view.remainingCents],
    [reserved, uncertain, confirmed, remaining],
  )
  assert.equal(reserved + uncertain + confirmed + remaining, view.policy.limitCents)
  assertAuditPayload(auditPayload(r, workspaceId))
}
function rehash(events) {
  let previous = '0'.repeat(64)
  for (const entry of events) {
    delete entry.hash
    entry.previous = previous
    entry.hash = createHash('sha256').update(canonical(entry)).digest('hex')
    previous = entry.hash
  }
  return previous
}

describe('Manual budget releases', { concurrency: availableParallelism() }, () => {
  it('starts empty, requires an explicit policy and locks that policy permanently', () => {
    const r = newRegister('Team')
    assert.equal(viewReleases(r), undefined)
    assert.throws(() => auditPayload(r, workspaceId), status(409))
    assert.throws(
      () => command(r, { action: 'reserve', campaignId: id(), checkId: id() }),
      status(409),
    )
    for (const patch of [
      { client: '' },
      { client: 42 },
      { currency: 'ABC' },
      { currency: 'usd' },
      { limitCents: 0 },
      { limitCents: 0.01 },
      { limitCents: 2 ** 53 },
      { limitCents: NaN },
      { limitCents: '1000' },
      { admin: true },
      { requestId: 'x' },
    ]) {
      assert.throws(() => command(r, { ...cap, ...patch }), status(400))
    }
    assert.equal(r.book, undefined)
    const limit = command(r, { ...cap, client: '  Cafe' + String.fromCodePoint(769) + '  North  ' })
    assert.equal(viewReleases(r).policy.client, client)
    assert.throws(() => command(r, cap), status(409))
    applyRelease(r, limit)
    assert.equal(viewReleases(r).eventCount, 1)
    balance(r, 0, 0, 0, 500000)
  })

  it('only authorizes individual matching approved lifetime rows of the same client and currency', () => {
    const r = newRegister('Team')
    const rows = [
      base,
      { ...base, campaignId: '2', basis: 'daily' },
      { ...base, campaignId: '3' },
      { ...base, campaignId: '4', accountId: '66', currency: 'CAD' },
      { ...base, campaignId: '5' },
      { ...base, campaignId: '6' },
    ]
    const [matched, ...denied] = rows.map((row, index) =>
      approval(r, row, index === 2 ? { client: 'Another firm' } : {}),
    )
    const pending = addCampaign(r, { ...base, client, campaignId: '7', validThrough: '2099-12-31' })
    denied.push(pending.campaign.id)
    const uploaded = rows.slice(0, 5)
    uploaded[4] = { ...uploaded[4], cents: base.cents + 1 }
    command(r, cap)
    assert.deepEqual(viewReleases(r).eligible, [])
    reconcile(r, uploaded, digest())
    const view = viewReleases(r)
    assert.deepEqual(view.eligible, [matched])
    for (const deniedId of denied) {
      assert.ok(view.blocked[deniedId])
      assert.throws(() => hold(r, deniedId), status(409))
    }
    hold(r, matched)
    balance(r, 300000, 0, 0, 200000)
  })

  it('keeps an otherwise eligible campaign visible when it cannot fit the remaining cap', () => {
    const { r, a, b, c } = fixture()
    hold(r, a)
    assert.ok(viewReleases(r).eligible.includes(c))
    const before = structuredClone(r)
    assert.throws(() => hold(r, c), status(409))
    assert.deepEqual(r, before)
    hold(r, b)
    balance(r, 500000, 0, 0, 0)
    assert.throws(() => hold(r, a), status(409))
    assert.equal(viewReleases(r).reservations.length, 2)
  })

  it('rejects old checks, mismatching actuals and modified approvals even with empty reasons', () => {
    const { r, rows, a, check } = fixture()
    reconcile(r, rows, digest())
    assert.throws(
      () => command(r, { action: 'reserve', campaignId: a, checkId: check.id }),
      status(409),
    )
    for (const mutate of [
      (row) => {
        row.actual.cents++
      },
      (row) => {
        row.actual.accountId = '222'
      },
      (row) => {
        row.actual.basis = 'daily'
      },
      (row) => {
        row.actual.currency = 'EUR'
      },
      (row) => {
        row.actual = null
      },
      (row) => {
        row.plan.decision.by = 'Somebody else'
      },
      (row) => {
        row.plan.id = id()
      },
    ]) {
      const scratch = structuredClone(r)
      mutate(scratch.checks[0].rows[0])
      assert.throws(() => hold(scratch, a), status(409))
    }
    r.checks[0].rows.push(structuredClone(r.checks[0].rows[0]))
    assert.throws(() => hold(r, a), status(409))
  })

  it('applies the fifteen-minute check cutoff on both reservation and dispatch', () => {
    const { r, a, b, check } = fixture()
    const cutoff = Date.parse(check.at) + 15 * minute
    const holdId = at(cutoff, () => hold(r, a).requestId)
    at(cutoff + 1, () => {
      assert.throws(() => hold(r, b), status(409))
      assert.throws(() => dispatch(r, holdId), status(409))
      assert.ok(viewReleases(r).blocked[a])
      cancel(r, holdId)
      balance(r, 0, 0, 0, 500000)
    })
  })

  it('returns a reservation at the exact ten-minute boundary with no synthetic ledger write', () => {
    const { r, a, b } = fixture()
    const { requestId } = hold(r, a)
    const expires = Date.parse(viewReleases(r).reservations[0].expiresAt)
    at(expires - 1, () => balance(r, 300000, 0, 0, 200000))
    at(expires, () => {
      assert.equal(viewReleases(r).reservations[0].status, 'expired')
      assert.equal(r.book.events.length, 2)
      assert.throws(() => dispatch(r, requestId), status(409))
      assert.throws(() => cancel(r, requestId), status(409))
      hold(r, b)
      hold(r, a)
      balance(r, 500000, 0, 0, 0)
    })
  })

  it('blocks dispatch on replacement export, revocation or expiration but permits cancellation', () => {
    for (const reason of ['replaced', 'revoked', 'expired']) {
      const { r, a, rows } = fixture()
      const { requestId } = hold(r, a)
      assert.equal(viewReleases(r).blocked[a], undefined)
      if (reason === 'replaced') reconcile(r, rows, digest())
      if (reason === 'revoked') revoke(r, a)
      if (reason === 'expired') r.campaigns.find((c) => c.id === a).validThrough = '2000-01-01'
      assert.ok(viewReleases(r).blocked[a])
      assert.throws(() => dispatch(r, requestId), status(409))
      cancel(r, requestId)
      balance(r, 0, 0, 0, 500000)
    }
  })

  it('holds an uncertain launch through revocation, timeouts and new exports until resolved', () => {
    for (const outcome of ['confirmed', 'failed']) {
      const { r, a, c, rows } = fixture()
      const { requestId } = hold(r, a)
      dispatch(r, requestId)
      revoke(r, a)
      reconcile(r, rows, digest())
      at(Date.now() + 7 * 86400000, () => {
        balance(r, 0, 300000, 0, 200000)
        assert.throws(() => cancel(r, requestId), status(409))
        assert.throws(() => dispatch(r, requestId), status(409))
        assert.throws(() => hold(r, c), status(409))
        settle(r, requestId, outcome)
        assert.throws(() => settle(r, requestId, 'failed'), status(409))
        const taken = outcome === 'confirmed' ? 300000 : 0
        balance(r, 0, 0, taken, 500000 - taken)
      })
    }
  })

  it('prevents a duplicate launch across approval versions of the same external campaign', () => {
    const { r, a, rows } = fixture({ limitCents: 900000 })
    const { requestId } = hold(r, a)
    dispatch(r, requestId)
    revoke(r, a)
    const replacement = approval(r, base)
    reconcile(r, rows, digest())
    assert.throws(() => hold(r, replacement), status(409))
    settle(r, requestId)
    assert.throws(() => hold(r, replacement), status(409))
    const independent = { ...base, accountId: '333' }
    const other = approval(r, independent)
    reconcile(r, [...rows, independent], digest())
    hold(r, other)
    balance(r, 300000, 0, 300000, 300000)
  })

  it('preserves a failed launch and allows a distinct retry after the failure was recorded', () => {
    const { r, a } = fixture()
    const first = hold(r, a)
    dispatch(r, first.requestId)
    settle(r, first.requestId, 'failed', 'Support ticket 605')
    const next = hold(r, a)
    assert.notEqual(next.requestId, first.requestId)
    const [pending, failed] = viewReleases(r).reservations
    assert.equal(pending.status, 'reserved')
    assert.equal(failed.reference, 'Support ticket 605')
    assert.equal(failed.status, 'failed')
    balance(r, 300000, 0, 0, 200000)
  })

  it('replays every successful request as a no-op and rejects key reuse for a different operation', () => {
    const { r, a, b, limit } = fixture()
    const first = hold(r, a)
    const second = hold(r, b)
    const actions = [
      limit,
      first,
      second,
      cancel(r, second.requestId),
      dispatch(r, first.requestId),
      settle(r, first.requestId),
    ]
    revoke(r, a)
    const version = r.book
    const before = structuredClone(version)
    for (const action of actions) {
      applyRelease(r, structuredClone(action))
      assert.equal(r.book, version)
      assert.deepEqual(r.book, before)
      assert.throws(
        () =>
          applyRelease(r, { action: 'cancel', reservationId: id(), requestId: action.requestId }),
        status(409),
      )
    }
    assert.throws(() => applyRelease(r, { ...actions.at(-1), reference: 'Other' }), status(409))
    balance(r, 0, 0, 300000, 200000)
  })

  it('refuses caller-supplied evidence, forged amounts and invalid settlement references', () => {
    const { r, a, check } = fixture()
    for (const extra of [
      { evidence: {} },
      { cents: 1 },
      { at: new Date().toISOString() },
      { checkId: 'bad' },
    ]) {
      assert.throws(
        () => command(r, { action: 'reserve', campaignId: a, checkId: check.id, ...extra }),
        status(400),
      )
    }
    const { requestId } = hold(r, a)
    assert.throws(() => settle(r, requestId), status(409))
    dispatch(r, requestId)
    for (const bad of [' ', 42, '=SUM(B2)', 'x'.repeat(161), 'one\nline'])
      assert.throws(() => settle(r, requestId, 'failed', bad), status(400))
    assert.throws(() => settle(r, requestId, 'unknown'), status(400))
    balance(r, 0, 300000, 0, 200000)
  })

  it('copies audit data and checks hashes, request uniqueness, policy scope and replayed balances', () => {
    const { r, a, b } = fixture()
    const first = hold(r, a)
    dispatch(r, first.requestId)
    settle(r, first.requestId)
    hold(r, b)
    const payload = auditPayload(r, workspaceId)
    assert.ok(!JSON.stringify(payload).includes(workspaceId))
    assert.ok(!JSON.stringify(payload).includes('links'))
    assert.ok(!JSON.stringify(payload).includes('note'))
    assert.equal(payload.tip, viewRegister(r).releases.tip)
    assertAuditPayload(payload)
    for (const alter of [
      (report) => {
        report.confirmedCents++
      },
      (report) => {
        report.tip = digest()
      },
      (report) => {
        report.events[1].evidence.cents = 1
      },
      (report) => {
        report.events[2].reference = 'unexpected'
      },
      (report) => {
        report.events.reverse()
      },
    ]) {
      const copy = structuredClone(payload)
      alter(copy)
      assert.throws(() => assertAuditPayload(copy))
    }
    for (const alter of [
      (events) => {
        events[1].evidence.client = 'Other client'
      },
      (events) => {
        events[1].evidence.currency = 'CAD'
      },
      (events) => {
        events[1].evidence.basis = 'daily'
      },
      (events) => {
        events[4].evidence.digest = digest()
      },
      (events) => {
        events[2].requestId = events[1].requestId
      },
      (events) => {
        events[3].reservationId = id()
      },
      (events) => {
        events[0].limitCents--
      },
    ]) {
      const copy = structuredClone(payload)
      alter(copy.events)
      copy.tip = rehash(copy.events)
      assert.throws(() => assertAuditPayload(copy))
    }
    payload.events[0].limitCents = 1
    assert.equal(viewReleases(r).policy.limitCents, 500000)
    r.book.events[0].limitCents = 1
    assert.throws(() => viewReleases(r))
    assert.throws(() => auditPayload(r, workspaceId))
    assert.throws(() => command(r, cap))
  })

  it('rejects a single cent above the safe-integer ceiling without adding two large values', () => {
    const r = newRegister('Agency')
    const full = { ...base, cents: Number.MAX_SAFE_INTEGER }
    const small = { ...base, campaignId: '22', cents: 1 }
    const large = approval(r, full)
    const tiny = approval(r, small)
    reconcile(r, [full, small], digest())
    command(r, { ...cap, limitCents: Number.MAX_SAFE_INTEGER })
    hold(r, large)
    assert.throws(() => hold(r, tiny), status(409))
    balance(r, Number.MAX_SAFE_INTEGER, 0, 0, 0)
  })

  it('keeps a final settlement slot even at the maximum history length', async () => {
    const r = newRegister('Stress')
    const row = {
      ...base,
      accountId: '9'.repeat(40),
      campaignId: '8'.repeat(40),
      name: '🎁'.repeat(200),
    }
    const client = '🎄'.repeat(100)
    const a = approval(r, row, { client })
    reconcile(r, [row], digest())
    command(r, { ...cap, client })
    const first = hold(r, a)
    dispatch(r, first.requestId)
    settle(r, first.requestId, 'failed', '🧾'.repeat(160))
    // Expand the same valid three-step history, assigning distinct IDs and
    // a monotone timestamp, to exercise a near-full ledger in one replay.
    const events = r.book.events
    const at = events.at(-1).at
    for (let i = 1; i < 99; i++) {
      const reservationId = id()
      events.push({ ...events[1], at, index: events.length + 1, requestId: reservationId })
      events.push({ ...events[2], at, index: events.length + 1, requestId: id(), reservationId })
      events.push({ ...events[3], at, index: events.length + 1, requestId: id(), reservationId })
    }
    rehash(events)
    const final = hold(r, a)
    dispatch(r, final.requestId)
    settle(r, final.requestId, 'failed', '🧾'.repeat(160))
    assert.equal(r.book.events.length, 301)
    assert.ok(Buffer.byteLength(JSON.stringify(r.book)) < 768 * 1024)
    assert.throws(() => hold(r, a), status(409))
    balance(r, 0, 0, 0, 500000)
    const replay = await replayAudit(auditPayload(r, workspaceId))
    assert.equal(replay.eventCount, 301)
    assert.equal(replay.reservations.length, 100)
    assert.equal(replay.remainingCents, 500000)
    assert.equal(replay.reservations[0].reference, '🧾'.repeat(160))
  })

  it('replays the recorded time in Web Crypto without inferring current approval eligibility', async () => {
    assert.equal(BrowserReleaseError, ReleaseError)
    const { r, a, b } = fixture()
    const first = hold(r, a)
    dispatch(r, first.requestId)
    hold(r, b)
    const cutoff = Date.parse(viewReleases(r).reservations[0].expiresAt)
    const before = at(cutoff - 1, () => auditPayload(r, workspaceId))
    const expired = at(cutoff, () => auditPayload(r, workspaceId))
    const [firstView, secondView] = await Promise.all([replayAudit(before), replayAudit(expired)])
    assert.equal(firstView.tip, secondView.tip)
    assert.equal(firstView.reservedCents, 200000)
    assert.equal(secondView.reservedCents, 0)
    assert.equal(secondView.uncertainCents, 300000)
    assert.deepEqual(secondView, {
      ...at(cutoff, () => viewReleases(r)),
      eligible: [],
      blocked: {},
    })
  })

  it('takes a detached snapshot before awaiting browser digests', async () => {
    const { r, a } = fixture()
    hold(r, a)
    const payload = auditPayload(r, workspaceId)
    const result = replayAudit(payload)
    payload.events[1].evidence.cents = 1
    payload.remainingCents = 499999
    payload.reservedCents = 1
    const view = await result
    assert.equal(view.reservedCents, 300000)
    assert.equal(view.remainingCents, 200000)
    await assert.rejects(replayAudit(payload), ReleaseError)
  })

  it('rejects malformed or inconsistent audit records in both runtimes', async () => {
    const { r, a, b } = fixture()
    const one = hold(r, a)
    dispatch(r, one.requestId)
    settle(r, one.requestId)
    hold(r, b)
    const source = auditPayload(r, workspaceId)
    const bad = []
    for (const change of [
      (report) => {
        report.remainingCents++
      },
      (report) => {
        report.tip = digest()
      },
      (report) => {
        report.events[1].hash = digest()
      },
      (report) => {
        report.events[1].evidence.name = 'changed but still well formed'
      },
      (report) => {
        report.events[3].previous = digest()
      },
      (report) => {
        report.events[2].unexpected = true
      },
      (report) => {
        report.events[1].evidence.name = '🎄'.repeat(200000)
      },
      (report) => {
        report.events = Array(302).fill(report.events[0])
      },
      (report) => {
        report.unrecognized = 'field'
      },
    ]) {
      const copy = structuredClone(source)
      change(copy)
      bad.push(copy)
    }
    // Even a rehashed ledger must honor scope, caps, references and chronology.
    for (const change of [
      (list) => {
        list[1].evidence.basis = 'daily'
      },
      (list) => {
        list[0].limitCents--
      },
      (list) => {
        list[4].evidence.digest = digest()
      },
      (list) => {
        list[3].reference = ''
      },
      (list) => {
        list[2].reservationId = id()
      },
      (list) => {
        list[4].at = '2000-01-01T00:00:00.000Z'
      },
    ]) {
      const copy = structuredClone(source)
      change(copy.events)
      copy.tip = rehash(copy.events)
      bad.push(copy)
    }
    await Promise.all(
      bad.map(async (report) => {
        assert.throws(() => assertAuditPayload(report), ReleaseError)
        await assert.rejects(replayAudit(report), ReleaseError)
      }),
    )
  })
})
