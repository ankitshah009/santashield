import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import {
  addCampaign,
  decide,
  newRegister,
  reconcile,
  RegisterError,
  reissue,
  revoke,
  viewApproval,
  viewRegister,
} from '../lib/register-engine.ts'

const digest = createHash('sha256').update('synthetic CSV').digest('hex')
const day = 86_400_000
const utcDay = (delta) => new Date(Date.now() + day * delta).toISOString().slice(0, 10)
const actual = Object.freeze({
  accountId: '1234567890',
  campaignId: '9007199254740993123',
  name: 'Holiday campaign',
  currency: 'USD',
  basis: 'lifetime',
  cents: 500_000,
})
const request = () => ({ ...actual, client: 'Evergreen Toys', validThrough: utcDay(60) })
const yes = Object.freeze({ result: 'approved', by: 'J. Martínez', note: 'Approved for launch.' })
const no = Object.freeze({ result: 'declined', by: 'Buyer', note: 'Please revise this amount.' })
const status = (code) => (error) => error instanceof RegisterError && error.status === code

function setup(decision) {
  const r = newRegister('Agency')
  const { campaign, token } = addCampaign(r, request())
  if (decision) decide(r, campaign.id, token, decision)
  return { r, id: campaign.id, token }
}

describe('Private campaign approvals', { concurrency: availableParallelism() }, () => {
  it('persists only token hashes and discloses a single approved scope to a guest', () => {
    const { r, id, token } = setup()
    const other = addCampaign(r, { ...request(), campaignId: '42', name: 'Private test campaign' })
    assert.match(id, /^[a-f0-9]{32}$/)
    assert.match(token, /^[A-Za-z0-9_-]{43}$/)
    assert.notEqual(token, other.token)
    assert.ok(!JSON.stringify(r).includes(token))
    for (const hash of Object.values(r.links)) {
      assert.match(hash, /^[a-f0-9]{64}$/)
      assert.ok(!JSON.stringify(viewRegister(r)).includes(hash))
    }
    const guest = viewApproval(r, id, token)
    assert.deepEqual(Object.keys(guest).sort(), ['campaign', 'workspace'])
    assert.equal(guest.campaign.cents, 500000)
    assert.equal(guest.campaign.campaignId, '9007199254740993123')
    assert.ok(!JSON.stringify(guest).includes(other.campaign.name))
    guest.campaign.cents = 123
    viewRegister(r).campaigns[0].name = 'Changed'
    assert.equal(viewApproval(r, id, token).campaign.cents, 500000)
    assert.equal(viewRegister(r).campaigns[0].name, other.campaign.name)
    assert.throws(() => viewApproval(r, id, other.token), status(404))
    assert.throws(() => viewApproval(r, other.campaign.id, token), status(404))
    assert.throws(() => viewApproval(r, '__proto__', token), status(404))
  })

  it('limits access to seven days and the inclusive UTC budget end date', () => {
    const { r, id, token } = setup()
    const campaign = viewApproval(r, id, token).campaign
    assert.equal(Date.parse(campaign.linkExpiresAt) - Date.parse(campaign.linkIssuedAt), 7 * day)
    const short = addCampaign(r, { ...request(), campaignId: '7', validThrough: utcDay(0) })
    assert.equal(short.campaign.linkExpiresAt, utcDay(1) + 'T00:00:00.000Z')
    r.campaigns[1].linkExpiresAt = new Date(Date.now() - 1).toISOString()
    assert.throws(() => viewApproval(r, id, token), status(404))
    assert.throws(() => decide(r, id, token, yes), status(404))
    const replacement = reissue(r, id)
    assert.equal(viewApproval(r, id, replacement).campaign.status, 'pending')
  })

  it('invalidates prior links, including after serialization and repeated submissions', () => {
    const { r, id, token } = setup()
    const replacement = reissue(r, id)
    assert.throws(() => decide(r, id, token, yes), status(404))
    const db = JSON.parse(JSON.stringify(r))
    decide(db, id, replacement, yes)
    assert.throws(() => decide(db, id, replacement, no), status(404))
    assert.throws(() => viewApproval(db, id, replacement), status(404))
    assert.throws(() => reissue(db, id), status(409))
    const decision = viewRegister(db).campaigns[0].decision
    assert.deepEqual(decision, { ...yes, at: decision.at })
    assert.equal(new Date(decision.at).toISOString(), decision.at)
    assert.deepEqual(db.links, {})
  })

  it('fails closed if a stored request changes after issue or a decision is incomplete', () => {
    const { r, id, token } = setup()
    for (const patch of [
      { accountId: '77' },
      { campaignId: '55' },
      { basis: 'daily' },
      { currency: 'CAD' },
      { cents: 1 },
      { name: 'Another plan' },
      { client: 'Another buyer' },
      { validThrough: utcDay(90) },
    ]) {
      const copy = structuredClone(r)
      Object.assign(copy.campaigns[0], patch)
      assert.throws(() => decide(copy, id, token, yes), status(404))
    }
    decide(r, id, token, yes)
    for (const decision of [
      undefined,
      { ...r.campaigns[0].decision, result: 'declined' },
      { ...r.campaigns[0].decision, at: r.campaigns[0].linkExpiresAt },
      { ...r.campaigns[0].decision, by: ' ' },
    ]) {
      const copy = structuredClone(r)
      copy.campaigns[0].decision = decision
      assert.ok(reconcile(copy, [actual], digest).rows[0].reasons.length)
    }
  })

  it('does not allow a caller to supply status, signature, time or a revised plan', () => {
    const { r, id, token } = setup()
    const before = structuredClone(r)
    for (const patch of [
      { by: ' ' },
      { by: 42 },
      { by: String.fromCodePoint(0x202e) + 'Impersonation' },
      { by: 'x'.repeat(101) },
      { result: 'yes' },
      { at: '2022-02-02' },
      { note: 'x'.repeat(501) },
      { note: 42 },
      { status: 'approved' },
      { signature: 'external' },
      { cents: 1 },
      { client: 'Other business' },
    ]) {
      assert.throws(() => decide(r, id, token, { ...yes, ...patch }), status(400))
    }
    assert.deepEqual(r, before)
    decide(r, id, token, { ...no, note: '' })
    assert.equal(viewRegister(r).campaigns[0].status, 'declined')
    assert.throws(() => revoke(r, id), status(409))
    assert.throws(() => reissue(r, id), status(409))
    assert.ok(reconcile(r, [actual], digest).rows[0].reasons.length)
  })

  it('rejects non-canonical, unsupported or fabricated budgets before mutation', () => {
    const r = newRegister('Agency')
    for (const values of [
      { basis: 'weekly' },
      { currency: 'ZZZ' },
      { client: '' },
      { client: '=invalid' },
      { name: '' },
      { accountId: '12e4' },
      { campaignId: '1.0' },
      { campaignId: 12 },
      { accountId: null },
      { validThrough: '2099-02-29' },
      { validThrough: '2040-12-12T00:00:00Z' },
      { validThrough: utcDay(-1) },
      { cents: 0 },
      { cents: -1 },
      { cents: NaN },
      { cents: 1.25 },
      { cents: '5000' },
      { cents: Number.MAX_SAFE_INTEGER + 1 },
      { cents: Infinity },
      { decision: yes },
      { status: 'approved' },
      { id: 'my-id' },
      { token: 'my-token' },
    ]) {
      assert.throws(() => addCampaign(r, { ...request(), ...values }), status(400))
    }
    for (const invalid of ['', '  ', null, 1, 'x'.repeat(101), '=2+3']) {
      assert.throws(() => newRegister(invalid), status(400))
    }
    assert.deepEqual(viewRegister(r), { name: 'Agency', campaigns: [], checks: [] })
  })

  it('prevents duplicate pending and approved budgets, even with formatting differences', () => {
    const { r, id, token } = setup()
    for (const accountId of ['123-456-7890', 'act_1234567890', actual.accountId]) {
      assert.throws(() => addCampaign(r, { ...request(), accountId }), status(409))
    }
    decide(r, id, token, yes)
    assert.throws(() => addCampaign(r, { ...request(), cents: 1 }), status(409))
    assert.throws(() => addCampaign(r, { ...request(), basis: 'daily' }), status(409))
    assert.throws(
      () => addCampaign(r, { ...request(), campaignId: '22', currency: 'EUR' }),
      status(409),
    )
    const other = addCampaign(r, { ...request(), accountId: '888', currency: 'EUR' })
    assert.equal(viewApproval(r, other.campaign.id, other.token).campaign.currency, 'EUR')
  })

  it('revokes before and after a decision and allows a fresh budget with an independent link', () => {
    const { r, id, token } = setup()
    revoke(r, id)
    assert.throws(() => viewApproval(r, id, token), status(404))
    const second = addCampaign(r, request())
    decide(r, second.campaign.id, second.token, yes)
    const approved = reconcile(r, [actual], digest)
    assert.deepEqual(approved.rows[0].reasons, [])
    revoke(r, second.campaign.id)
    const revoked = reconcile(r, [actual], digest)
    assert.ok(revoked.rows[0].reasons.length)
    assert.equal(revoked.rows[0].plan.status, 'revoked')
    assert.equal(revoked.rows[0].plan.decision.by, yes.by)
    assert.ok(revoked.rows[0].plan.revokedAt)
    assert.deepEqual(viewRegister(r).checks[1], approved)
    assert.throws(() => revoke(r, second.campaign.id), status(409))
  })

  it('expires approvals at read and reconciliation time without rewriting old checks', () => {
    const { r } = setup(yes)
    const earlier = reconcile(r, [actual], digest)
    r.campaigns[0].validThrough = utcDay(-1)
    assert.equal(viewRegister(r).campaigns[0].status, 'expired')
    const stale = reconcile(r, [actual], digest)
    assert.ok(stale.rows[0].reasons.length)
    assert.equal(stale.rows[0].plan.status, 'expired')
    const next = addCampaign(r, request())
    assert.equal(reconcile(r, [actual], digest).rows[0].plan.id, next.campaign.id)
    assert.deepEqual(viewRegister(r).checks.at(-1), earlier)
  })

  it('requires exact cents, currency, basis and both IDs, while names remain descriptive', () => {
    const { r } = setup(yes)
    for (const patch of [
      { cents: actual.cents - 1 },
      { cents: actual.cents + 1 },
      { basis: 'daily' },
      { currency: 'EUR' },
      { campaignId: '912' },
      { accountId: '987' },
    ]) {
      const report = reconcile(r, [{ ...actual, ...patch }], digest)
      assert.ok(report.rows.every((row) => row.reasons.length))
      if (patch.campaignId || patch.accountId) {
        assert.equal(report.rows.length, 2)
        assert.equal(report.rows[0].plan, null)
        assert.equal(report.rows[1].actual, null)
        assert.equal(report.rows[1].plan.campaignId, actual.campaignId)
      }
    }
    const renamed = reconcile(r, [{ ...actual, name: 'Renamed' }], digest)
    assert.deepEqual(renamed.rows[0].reasons, [])
  })

  it('keeps unapproved, duplicate, ambiguous and conflicting rows out of the matched set', () => {
    const { r, id, token } = setup()
    assert.ok(reconcile(r, [actual], digest).rows[0].reasons.length)
    decide(r, id, token, yes)
    const duplicate = reconcile(r, [actual, { ...actual, accountId: 'act_1234567890' }], digest)
    assert.equal(duplicate.rows.length, 2)
    assert.ok(duplicate.rows.every((row) => row.reasons.length))
    const mixed = reconcile(r, [actual, { ...actual, campaignId: '8', currency: 'EUR' }], digest)
    assert.ok(mixed.rows.every((row) => row.reasons.length))
    r.campaigns.push({ ...r.campaigns[0], id: 'a'.repeat(32) })
    const ambiguous = reconcile(r, [actual], digest)
    assert.equal(ambiguous.rows[0].plan, null)
    assert.ok(ambiguous.rows[0].reasons.length)
  })

  it('reports all missing live approvals and retains immutable, detached check snapshots', () => {
    const { r } = setup(yes)
    const missing = addCampaign(r, { ...request(), campaignId: '111' })
    decide(r, missing.campaign.id, missing.token, yes)
    addCampaign(r, { ...request(), campaignId: '222' })
    const imported = [{ ...actual }]
    const report = reconcile(r, imported, digest)
    assert.equal(report.rows.length, 2)
    assert.equal(report.rows[1].plan.id, missing.campaign.id)
    assert.equal(report.rows[1].actual, null)
    assert.ok(report.rows[1].reasons.length)
    imported[0].cents = 1
    report.rows[0].actual.cents = 2
    report.rows[0].plan.decision.note = 'overwritten'
    const saved = viewRegister(r).checks[0]
    assert.equal(saved.digest, digest)
    assert.equal(saved.rows[0].actual.cents, actual.cents)
    assert.equal(saved.rows[0].plan.decision.note, yes.note)
  })

  it('refuses malformed imports or digests and bounds campaign and check history', () => {
    const r = newRegister('Agency')
    for (let i = 1; i <= 100; i++) addCampaign(r, { ...request(), campaignId: String(i) })
    assert.throws(() => addCampaign(r, request()), status(409))
    for (const rows of [
      [],
      new Array(1),
      new Array(201).fill(actual),
      [null],
      [{ ...actual, extra: 1 }],
    ]) {
      assert.throws(() => reconcile(r, rows, digest), status(400))
    }
    for (const bad of ['', '0'.repeat(63), 'z'.repeat(64), 123]) {
      assert.throws(() => reconcile(r, [actual], bad), status(400))
    }
    assert.equal(r.checks.length, 0)
    const ids = Array.from({ length: 31 }, () => reconcile(r, [actual], digest).id)
    assert.deepEqual(
      viewRegister(r).checks.map((c) => c.id),
      ids.slice(1).reverse(),
    )
    assert.ok(Buffer.byteLength(JSON.stringify(r)) <= 3 * 1024 * 1024)
  })

  it('keeps the newest complete checks within the private UTF-8 byte limit', () => {
    const { r } = setup(yes)
    const rows = Array.from({ length: 200 }, (_, i) => ({
      ...actual,
      name: '🎄'.repeat(200),
      campaignId: String(i + 1),
    }))
    const ids = Array.from({ length: 19 }, () => reconcile(r, rows, digest).id)
    assert.ok(r.checks.length > 0 && r.checks.length < ids.length)
    assert.deepEqual(
      r.checks.map((c) => c.id),
      ids.reverse().slice(0, r.checks.length),
    )
    assert.ok(r.checks.every((c) => c.rows.length === 201 && c.rows.at(-1).actual === null))
    assert.ok(Buffer.byteLength(JSON.stringify(r)) <= 3 * 1024 * 1024)
  })
})
