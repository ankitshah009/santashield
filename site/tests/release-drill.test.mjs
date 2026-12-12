import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { signed } from '../lib/proof.ts'
import { buildReleaseDrill, buildSampleAudit } from '../lib/release-drill.ts'
import { assertAuditPayload } from '../lib/release-engine.ts'

describe('Juniper Travel release walkthrough', { concurrency: availableParallelism() }, () => {
  it('reconciles three independent approvals against a single fresh campaign export', () => {
    const [{ workspace }] = buildReleaseDrill()
    const { campaigns, checks, releases } = workspace
    assert.deepEqual(releases.policy, {
      client: 'Juniper Travel',
      currency: 'USD',
      limitCents: 500_000,
    })
    assert.equal(campaigns.length, 3)
    assert.equal(new Set(campaigns.map((c) => c.accountId)).size, 3)
    assert.equal(checks.length, 1)
    const [check] = checks
    assert.equal(check.rows.length, 3)
    assert.deepEqual(
      campaigns.map((c) => c.name),
      ['Lisbon', 'Kyoto', 'Sedona'],
    )
    assert.deepEqual(releases.eligible.toSorted(), campaigns.map((c) => c.id).sort())
    const csv = ['Account ID,Campaign ID,Campaign name,Currency,Lifetime budget']
    for (const [index, { plan, actual, reasons }] of check.rows.entries()) {
      assert.deepEqual(reasons, [])
      assert.deepEqual(plan, campaigns[index])
      assert.equal(plan.status, 'approved')
      assert.equal(plan.decision.result, 'approved')
      assert.ok(plan.linkIssuedAt <= plan.decision.at && plan.decision.at < plan.linkExpiresAt)
      assert.ok(plan.decision.at <= check.at)
      assert.equal(plan.client, releases.policy.client)
      assert.deepEqual(actual, {
        accountId: plan.accountId,
        campaignId: plan.campaignId,
        name: plan.name,
        currency: 'USD',
        basis: 'lifetime',
        cents: 200_000,
      })
      assert.equal(plan.cents, actual.cents)
      csv.push([actual.accountId, actual.campaignId, actual.name, 'USD', '2000.00'].join(','))
    }
    assert.equal(check.digest, createHash('sha256').update(csv.join('\r\n')).digest('hex'))
    assert.equal(
      campaigns.reduce((sum, c) => sum + c.cents, 0) - releases.policy.limitCents,
      100_000,
    )
  })

  it('keeps the shared limit intact across refusal, replay, failure and a successful retry', () => {
    const views = buildReleaseDrill().map(({ workspace }) => workspace.releases)
    assert.deepEqual(
      views.map((v) => [v.reservedCents, v.uncertainCents, v.confirmedCents, v.remainingCents]),
      [
        [0, 0, 0, 500_000],
        [400_000, 0, 0, 100_000],
        [200_000, 200_000, 0, 100_000],
        [200_000, 200_000, 0, 100_000],
        [200_000, 0, 0, 300_000],
        [400_000, 0, 0, 100_000],
      ],
    )
    assert.deepEqual(
      views.map((v) => v.eventCount),
      [1, 3, 4, 4, 5, 6],
    )
    assert.deepEqual(views[2], views[3])
    const status = (view) => Object.fromEntries(view.reservations.map((r) => [r.name, r.status]))
    assert.deepEqual(status(views[1]), { Lisbon: 'reserved', Kyoto: 'reserved' })
    assert.deepEqual(status(views[2]), { Lisbon: 'uncertain', Kyoto: 'reserved' })
    assert.deepEqual(status(views[4]), { Lisbon: 'failed', Kyoto: 'reserved' })
    assert.deepEqual(status(views[5]), { Lisbon: 'failed', Kyoto: 'reserved', Sedona: 'reserved' })
    const lisbon = views[4].reservations.find((r) => r.name === 'Lisbon')
    assert.equal(lisbon.reference, 'JT-418')
    assert.ok(lisbon.reservedAt <= lisbon.dispatchedAt && lisbon.dispatchedAt <= lisbon.resolvedAt)
    assert.equal(lisbon.id, views[1].reservations.find((r) => r.name === 'Lisbon').id)
  })

  it('returns detached public views with no reusable links or private release records', () => {
    const stages = buildReleaseDrill()
    const first = stages[0].workspace
    for (const { title, body, workspace } of stages) {
      assert.ok(title.trim() && body.trim())
      assert.deepEqual(Object.keys(workspace).sort(), ['campaigns', 'checks', 'name', 'releases'])
      assert.doesNotMatch(JSON.stringify(workspace), /"(token|links|book|events|signature|code)":/)
      assert.deepEqual(workspace.checks, first.checks)
      for (const hold of workspace.releases.reservations) {
        assert.equal(hold.checkId, first.checks[0].id)
        assert.equal(hold.campaignId, first.campaigns.find((c) => c.name === hold.name).id)
      }
    }
    first.campaigns[0].name = 'Changed in one snapshot'
    first.checks[0].rows[0].actual.cents = 1
    assert.equal(stages[1].workspace.campaigns[0].name, 'Lisbon')
    assert.equal(stages[1].workspace.checks[0].rows[0].actual.cents, 200_000)
    assert.notEqual(buildReleaseDrill()[0].workspace.checks[0].id, first.checks[0].id)
  })

  it('prepares new checks and approval dates across leap days and UTC year boundaries', (t) => {
    for (const iso of ['2028-02-29T23:59:59.999Z', '2040-12-31T23:59:59.999Z']) {
      const clock = t.mock.method(Date, 'now', () => Date.parse(iso))
      try {
        const { workspace } = buildReleaseDrill().at(-1)
        assert.equal(workspace.checks[0].at, iso)
        assert.ok(workspace.campaigns.every((c) => c.validThrough > iso.slice(0, 10)))
        assert.equal(workspace.releases.remainingCents, 100_000)
      } finally {
        clock.mock.restore()
      }
    }
  })
})

describe('Fictional release audit', { concurrency: availableParallelism() }, () => {
  it('exports only the signed final ledger and marks the client inside the signed content', () => {
    const sample = JSON.parse(JSON.stringify(buildSampleAudit()))
    assert.deepEqual(Object.keys(sample).sort(), ['payload', 'public_key', 'signature'])
    assert.doesNotMatch(JSON.stringify(sample), /"(token|links|privateKey|code|decision|note)":/)
    const { payload } = sample
    assertAuditPayload(payload)
    const { events } = payload
    assert.deepEqual(
      events.map((event) => event.action),
      ['setLimit', 'reserve', 'reserve', 'dispatch', 'settle', 'reserve'],
    )
    const [policy, lisbon, kyoto, handoff, outcome, sedona] = events
    assert.equal(policy.client, 'Juniper Travel (fictional sample)')
    assert.equal(policy.limitCents, 500_000)
    assert.equal(policy.currency, 'USD')
    const reservations = [lisbon, kyoto, sedona]
    assert.deepEqual(
      reservations.map((r) => r.evidence.name),
      ['Lisbon', 'Kyoto', 'Sedona'],
    )
    assert.ok(reservations.every((r) => r.evidence.client === policy.client))
    assert.equal(handoff.reservationId, lisbon.requestId)
    assert.equal(outcome.reservationId, lisbon.requestId)
    assert.equal(outcome.outcome, 'failed')
    assert.equal(outcome.reference, 'JT-418')
    assert.equal(payload.tip, sedona.hash)
    const final = buildReleaseDrill().at(-1).workspace.releases
    for (const key of ['reservedCents', 'uncertainCents', 'confirmedCents', 'remainingCents']) {
      assert.equal(payload[key], final[key])
    }
  })

  it('uses a disposable Ed25519 key per sample and rejects altered or swapped evidence', async () => {
    const sample = buildSampleAudit()
    const other = buildSampleAudit()
    assert.match(sample.public_key, /^[0-9a-f]{64}$/)
    assert.match(sample.signature, /^[0-9a-f]{128}$/)
    assert.notEqual(sample.public_key, other.public_key)
    assert.notEqual(sample.payload.workspaceHash, other.payload.workspaceHash)
    await signed(sample, sample.public_key)
    await signed(other, other.public_key)
    await assert.rejects(signed(sample, other.public_key))
    await assert.rejects(signed({ ...sample, public_key: other.public_key }, other.public_key))
    const stripped = structuredClone(sample)
    stripped.payload.events[0].client = 'Juniper Travel'
    await assert.rejects(signed(stripped, sample.public_key))
    sample.payload.remainingCents++
    await assert.rejects(signed(sample, sample.public_key))
    assert.throws(() => assertAuditPayload(sample.payload))
  })
})
