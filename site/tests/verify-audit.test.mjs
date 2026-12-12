import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync, sign } from 'node:crypto'
import { availableParallelism } from 'node:os'
import { describe, it, mock } from 'node:test'
import { canonical } from '../lib/proof.ts'
import { newRegister, addCampaign, decide, reconcile } from '../lib/register-engine.ts'
import { applyRelease, auditPayload } from '../lib/release-engine.ts'
import { verifyAudit } from '../lib/verify-audit.ts'

const issuer = generateKeyPairSync('ed25519')
const other = generateKeyPairSync('ed25519')
const key = (pair) =>
  pair.publicKey.export({ format: 'der', type: 'spki' }).subarray(-32).toString('hex')
const pin = key(issuer)
const bytes = (raw) => new TextEncoder().encode(raw).buffer
const sha = (text) => createHash('sha256').update(text).digest('hex')
const at = (minute) => Date.UTC(2026, 10, 1, 12, minute)
const iso = (minute) => new Date(at(minute)).toISOString()
const client = 'Étoiles 冬 🎄'
const workspace = '1'.repeat(64)
const usd = {
  accountId: '1234567',
  campaignId: '9007199254740993999',
  name: 'Truck: "red" \\ deluxe',
  currency: 'USD',
  basis: 'lifetime',
  cents: 125000,
}
const second = { ...usd, campaignId: '123456789', name: 'Third day \u2603', cents: 200000 }

// Build real ledger snapshots before starting any async tests. The issuer is
// independent from Web Crypto, and the browser module has no signing code.
function history() {
  let minute = 0
  const clock = mock.method(Date, 'now', () => at(minute))
  try {
    const r = newRegister('Test agency')
    function approve(row) {
      const { campaign, token } = addCampaign(r, { ...row, client, validThrough: '2026-12-31' })
      decide(r, campaign.id, token, { result: 'approved', by: 'Test buyer', note: 'Approved' })
      return campaign.id
    }
    const firstId = approve(usd)
    const nextId = approve(second)
    const limit = 500000
    applyRelease(r, {
      action: 'setLimit',
      requestId: '1'.repeat(32),
      client,
      currency: 'USD',
      limitCents: limit,
    })
    const start = auditPayload(r, workspace)
    minute = 1
    const firstCheck = reconcile(r, [usd, second], sha('first CSV'))
    minute = 2
    const reservationId = '2'.repeat(32)
    applyRelease(r, {
      action: 'reserve',
      requestId: reservationId,
      campaignId: firstId,
      checkId: firstCheck.id,
    })
    const reserved = auditPayload(r, workspace)
    minute = 3
    applyRelease(r, { action: 'dispatch', requestId: '3'.repeat(32), reservationId })
    const pending = auditPayload(r, workspace)
    minute = 4
    applyRelease(r, {
      action: 'settle',
      requestId: '4'.repeat(32),
      reservationId,
      outcome: 'confirmed',
      reference: 'Référence № 42',
    })
    minute = 5
    const nextCheck = reconcile(r, [usd, second], sha('another CSV'))
    applyRelease(r, {
      action: 'reserve',
      requestId: '5'.repeat(32),
      campaignId: nextId,
      checkId: nextCheck.id,
    })
    const latest = auditPayload(r, workspace)
    minute = 15
    const expired = auditPayload(r, workspace)
    return { start, reserved, pending, latest, expired, firstCheck, nextCheck }
  } finally {
    clock.mock.restore()
  }
}
const { start, reserved, pending, latest, expired, firstCheck, nextCheck } = history()
function envelope(payload, pair = issuer) {
  return {
    payload,
    public_key: key(pair),
    signature: sign(null, Buffer.from(canonical(payload)), pair.privateKey).toString('hex'),
  }
}
const file = (payload, pair) => bytes(JSON.stringify(envelope(payload, pair)))
const snapshot = file(latest)

describe('browser release audit', { concurrency: availableParallelism() }, () => {
  it('replays all four balances and exposes only the signed export hashes', async () => {
    const result = await verifyAudit(snapshot, pin, file(reserved))
    assert.equal(result.book.policy.client, client)
    assert.equal(result.book.confirmedCents, 125000)
    assert.equal(result.book.reservedCents, 200000)
    assert.equal(result.book.remainingCents, 175000)
    assert.equal(result.book.uncertainCents, 0)
    assert.deepEqual(result.sources, {
      [firstCheck.id]: firstCheck.digest,
      [nextCheck.id]: nextCheck.digest,
    })
    assert.equal(result.at, iso(5))
    assert.equal(result.workspaceHash, latest.workspaceHash)
    assert.equal(result.tip, latest.tip)
    assert.equal(result.eventCount, 5)
    assert.equal(result.book.reservations[1].name, usd.name)
    assert.equal((await verifyAudit(file(pending), pin)).book.uncertainCents, 125000)
    assert.deepEqual((await verifyAudit(file(start), pin)).sources, {})
  })

  it('allows equivalent event formatting and a later expiry with no new events', async () => {
    const previous = bytes(canonical(envelope(latest)))
    const result = await verifyAudit(file(expired), pin, previous)
    assert.equal(result.tip, latest.tip)
    assert.equal(result.book.reservations[0].status, 'expired')
    assert.equal(result.book.remainingCents, 375000)
    assert.equal((await verifyAudit(snapshot, pin, previous)).tip, latest.tip)
  })

  it('requires a trusted issuer and detects a changed signature or replacement key', async () => {
    for (const value of [undefined, '', 'ab', 'a'.repeat(65), 'G'.repeat(64), 'A'.repeat(64)])
      await assert.rejects(verifyAudit(snapshot, value), /trusted/)
    await assert.rejects(verifyAudit(snapshot, key(other)), /different signing key/)
    await assert.rejects(verifyAudit(file(latest, other), pin), /different signing key/)
    const swapped = { ...envelope(latest, other), public_key: pin }
    await assert.rejects(verifyAudit(bytes(JSON.stringify(swapped)), pin), /signature is invalid/)
    const altered = envelope(structuredClone(latest))
    altered.payload.confirmedCents++
    await assert.rejects(verifyAudit(bytes(JSON.stringify(altered)), pin), /signature is invalid/)
  })

  it('rejects inconsistent information even if signed by the expected issuer', async () => {
    for (const change of [
      (p) => (p.tip = 'a'.repeat(64)),
      (p) => p.confirmedCents++,
      (p) => (p.events[1].evidence.digest = sha('substituted CSV')),
      (p) => (p.events[2].previous = '0'.repeat(64)),
      (p) => (p.at = iso(0)),
    ]) {
      const data = structuredClone(latest)
      change(data)
      await assert.rejects(verifyAudit(file(data), pin), /ledger or balance/)
    }
  })

  it('authenticates and replays the earlier file before accepting continuity', async () => {
    await assert.rejects(verifyAudit(snapshot, pin, file(reserved, other)), /previous.*signing key/)
    const broken = { ...envelope(reserved), signature: '0'.repeat(128) }
    await assert.rejects(
      verifyAudit(snapshot, pin, bytes(JSON.stringify(broken))),
      /previous.*signature/,
    )
    await assert.rejects(
      verifyAudit(snapshot, pin, file({ ...reserved, remainingCents: 0 })),
      /previous.*ledger/,
    )
  })

  it('detects different workspaces, valid forks, truncation, reordered time and backdating', async () => {
    await assert.rejects(
      verifyAudit(snapshot, pin, file({ ...start, workspaceHash: sha('other') })),
      /different workspaces/,
    )
    const fork = structuredClone(start)
    fork.events[0].requestId = 'f'.repeat(32)
    const { hash, ...body } = fork.events[0]
    fork.events[0].hash = fork.tip = sha(canonical(body))
    assert.notEqual(fork.tip, hash)
    await verifyAudit(file(fork), pin)
    await assert.rejects(verifyAudit(snapshot, pin, file(fork)), /changes events/)
    await assert.rejects(verifyAudit(file({ ...start, at: iso(6) }), pin, snapshot), /shorter/)
    await assert.rejects(verifyAudit(snapshot, pin, file(expired)), /older/)
    await assert.rejects(verifyAudit(snapshot, pin, file({ ...start, at: iso(3) })), /predates/)
  })

  it('rejects duplicate and escaped field aliases even when the last value verifies', async () => {
    const json = JSON.stringify(envelope(latest))
    for (const [key, earlier] of [
      ['"public_key":', '"public_key":"discarded",'],
      ['"tip":', '"\\u0074ip":false,'],
      ['"digest":', '"digest":null,'],
      ['"cents":', '"\\u0063ents":{"old":1},'],
    ]) {
      const ambiguous = json.replace(key, earlier + key)
      assert.notEqual(ambiguous, json)
      assert.deepEqual(JSON.parse(ambiguous), JSON.parse(json))
      await assert.rejects(verifyAudit(bytes(ambiguous), pin), /valid release audit/)
    }
  })

  it('rejects rounded, exponent, non-finite and out-of-range amounts before verification', async () => {
    const json = JSON.stringify(envelope(start))
    for (const value of [
      '500000.00',
      '500000.000000000001',
      '5e5',
      '5E+5',
      'Infinity',
      'NaN',
      '9007199254740993',
    ]) {
      const changed = json.replace('"limitCents":500000', '"limitCents":' + value)
      assert.notEqual(json, changed)
      await assert.rejects(verifyAudit(bytes(changed), pin), /valid release audit/)
    }
    await assert.rejects(
      verifyAudit(bytes(json.replace('"reservedCents":0', '"reservedCents":-0')), pin),
      /valid release audit/,
    )
  })

  it('fails safely on malformed Unicode and structure without returning file content', async () => {
    const json = JSON.stringify(envelope(latest))
    for (const raw of [
      new Uint8Array([0xc0, 0xaf]).buffer,
      bytes('\ufeff' + json),
      bytes(json.replace(client, 'private\\ud800')),
      bytes(json.replace('"signature"', '"\\udfff"')),
      bytes(json.replace('{"payload":', '{"another":1,"payload":')),
      bytes('['.repeat(20000) + '0' + ']'.repeat(20000)),
      bytes('private invalid content'),
    ]) {
      await assert.rejects(
        verifyAudit(raw, pin),
        (err) => err.message.includes('valid release audit') && !err.message.includes('private'),
      )
    }
  })

  it('enforces the four MiB limit per input, including the previous audit', async () => {
    const limit = 4 * 1024 * 1024
    const boundary = new Uint8Array(limit).fill(32)
    boundary.set(new Uint8Array(snapshot))
    assert.equal((await verifyAudit(boundary.buffer, pin)).tip, latest.tip)
    for (const invalid of [new ArrayBuffer(0), new ArrayBuffer(limit + 1)]) {
      await assert.rejects(verifyAudit(invalid, pin), /current.*4 MiB/)
      await assert.rejects(verifyAudit(snapshot, pin, invalid), /previous.*4 MiB/)
    }
  })
})
