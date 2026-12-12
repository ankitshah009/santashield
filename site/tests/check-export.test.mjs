import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { parseBudgets } from '../lib/budget-import.ts'
import { checkCsv, proofJson } from '../lib/check-export.ts'
import { addCampaign, decide, newRegister, reconcile, revoke } from '../lib/register-engine.ts'

const budget = {
  accountId: '0000123456789012345678901234567890123456',
  campaignId: '1234567890123456789012345678901234567890',
  name: 'Winter “Bright”, 12" truck',
  basis: 'daily',
  currency: 'USD',
  cents: 500001,
}
const plan = {
  ...budget,
  id: '1'.repeat(32),
  client: 'Crème, Toys 🎁',
  status: 'approved',
  validThrough: '2026-12-24',
  createdAt: '2026-12-12T02:00:00.000Z',
  linkIssuedAt: '2026-12-12T02:15:00.000Z',
  linkExpiresAt: '2026-12-19T02:15:00.000Z',
  decision: {
    result: 'approved',
    by: 'Léa',
    note: 'Advised "one, only".\r\nConfirm before launch.',
    at: '2026-12-12T02:30:00.000Z',
  },
}
const match = { plan, actual: budget, reasons: [] }
const report = (...rows) => ({
  id: '2'.repeat(32),
  at: '2026-12-12T14:43:27.001Z',
  digest: '1a'.repeat(32),
  rows,
})

// Read the promised spreadsheet dialect independently, including the BOM,
// CRLF terminators, embedded commas, doubled quotes and empty fields.
function read(check) {
  const csv = checkCsv(check)
  assert.equal(csv.charCodeAt(0), 0xfeff)
  assert(csv.endsWith('\r\n'))
  const lines = csv.slice(1, -2).split('\r\n')
  assert.equal(lines.length, 1 + check.rows.length)
  const [header, ...rows] = lines.map((line) => {
    assert.doesNotMatch(line, /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u)
    const parts = [...line.matchAll(/"((?:[^"]|"")*)"(?=,|$)/gu)]
    assert.equal(parts.map((part) => part[0]).join(','), line)
    return parts.map((part) => part[1].replaceAll('""', '"'))
  })
  assert.equal(new Set(header).size, header.length)
  return rows.map((fields) => {
    assert.equal(fields.length, header.length)
    return Object.fromEntries(header.map((column, i) => [column, fields[i]]))
  })
}

const delta = 'Net change (export minus plan)'
describe('Budget comparison downloads', { concurrency: availableParallelism() }, () => {
  it('exports a real comparison without the approval token or later status changes', () => {
    const register = newRegister('Campaign finance')
    const { campaign, token } = addCampaign(register, {
      ...budget,
      client: plan.client,
      validThrough: '2099-12-31',
    })
    const hash = register.links[campaign.id]
    decide(register, campaign.id, token, { result: 'approved', by: 'Léa', note: 'Release one.' })
    const csv =
      '\uFEFFAccount ID,Campaign ID,Campaign name,Currency,Budget type,Budget\r\n' +
      [budget.accountId, budget.campaignId, 'Holiday Édition', 'USD', 'daily', '50000.01'].join(
        ',',
      ) +
      '\r\n'
    const digest = createHash('sha256').update(csv, 'utf8').digest('hex')
    const check = reconcile(register, parseBudgets(csv), digest)
    revoke(register, campaign.id)
    const [row] = read(check)
    assert.equal(row['Plan status'], 'approved')
    assert.equal(row['Export campaign'], 'Holiday Édition')
    assert.equal(row[delta], '45000.00')
    assert.equal(row.Reasons, 'Above budget')
    const snapshot = proofJson(check, register.name)
    assert.equal(JSON.parse(snapshot).source.digest, digest)
    assert.deepEqual(JSON.parse(snapshot).check, register.checks[0])
    for (const file of [snapshot, checkCsv(check)]) {
      assert(!file.includes(token))
      assert(!file.includes(hash))
    }
  })

  it('keeps long and zero-prefixed IDs as text without formula wrappers', () => {
    const check = report(match)
    const [row] = read(check)
    for (const side of ['Plan', 'Export']) {
      assert.equal(row[side + ' account ID'], "'" + budget.accountId)
      assert.equal(row[side + ' campaign ID'], "'" + budget.campaignId)
      assert.equal(row[side + ' campaign'], budget.name)
      assert.equal(row[side + ' budget kind'], 'daily')
      assert.equal(row[side + ' currency'], 'USD')
    }
    assert.equal(row['Check ID'], "'" + check.id)
    assert.equal(row['Plan ID'], "'" + plan.id)
    assert.equal(row['Source CSV SHA-256'], check.digest)
    assert.equal(row.Result, 'Matched')
    assert.equal(row.Reasons, '')
    assert.equal(row.Client, plan.client)
    assert.equal(row['Decision note'], 'Advised "one, only". Confirm before launch.')
    assert.equal(row['Reviewer (as entered)'], plan.decision.by)
    assert.equal(row['Decision at (UTC)'], plan.decision.at)
    assert.equal(row['Checked at (UTC)'], check.at)
    assert.equal(row['Valid through (UTC)'], plan.validThrough)
    assert.equal(row[delta], '0.00')
  })

  it('keeps dated decisions distinct from subsequent revocation', () => {
    const check = report({
      ...match,
      plan: { ...plan, status: 'revoked', revokedAt: '2026-12-12T06:12:04-08:00' },
      reasons: ['Approval revoked', 'Above budget'],
      actual: { ...budget, cents: 500002 },
    })
    const [row] = read(check)
    assert.equal(row['Plan status'], 'revoked')
    assert.equal(row.Decision, 'approved')
    assert.equal(row['Revoked at (UTC)'], '2026-12-12T14:12:04.000Z')
    assert.equal(row['Plan created at (UTC)'], plan.createdAt)
    assert.equal(row['Link issued at (UTC)'], plan.linkIssuedAt)
    assert.equal(row['Link expires at (UTC)'], plan.linkExpiresAt)
    assert.equal(row.Result, 'Needs review')
    assert.equal(row.Reasons, 'Approval revoked | Above budget')
  })

  it('renders increases and decreases at exact cent precision, including near the safe-integer limit', () => {
    for (const [cents, expected, change] of [
      [500002, '5000.02', '0.01'],
      [500000, '5000.00', '-0.01'],
      [2, '0.02', '-4999.99'],
      [0, '0.00', '-5000.01'],
      [Number.MAX_SAFE_INTEGER, "'90071992547409.91", "'90071992542409.90"],
    ]) {
      const [row] = read(report({ ...match, actual: { ...budget, cents } }))
      assert.equal(row['Plan amount'], '5000.01')
      assert.equal(row['Export amount'], expected)
      assert.equal(row[delta], change)
    }
    for (const cents of [NaN, Infinity, 0.25, Number.MAX_SAFE_INTEGER + 1]) {
      assert.throws(() => checkCsv(report({ ...match, actual: { ...budget, cents } })), RangeError)
    }
  })

  it('does not invent missing amounts, approvals, or totals for unrelated rows', () => {
    const [missing, unplanned] = read(
      report(
        { plan, actual: null, reasons: ['Missing from export'] },
        { plan: null, actual: budget, reasons: ['No matching campaign'] },
      ),
    )
    assert.equal(missing['Export amount'], '')
    assert.equal(missing['Export account ID'], '')
    assert.equal(missing[delta], '')
    assert.equal(unplanned['Plan amount'], '')
    assert.equal(unplanned.Client, '')
    assert.equal(unplanned.Decision, '')
    assert.equal(unplanned[delta], '')
    assert.deepEqual(read(report()), [])
  })

  it('leaves the difference blank when the export cannot be compared safely', () => {
    for (const patch of [
      { basis: 'lifetime' },
      { currency: 'CAD' },
      { accountId: '2' },
      { campaignId: '4' },
    ]) {
      const [row] = read(report({ ...match, actual: { ...budget, cents: 56, ...patch } }))
      assert.equal(row[delta], '')
    }
    for (const reason of ['Duplicate campaign in export', 'Conflicting account currencies']) {
      const [row] = read(report({ ...match, reasons: [reason, 'Above budget'] }))
      assert.equal(row[delta], '')
    }
  })

  it('protects text cells even after whitespace and Unicode prefix normalization', () => {
    for (const value of [
      '=1+1',
      ' @abc',
      ' +7',
      '-4',
      '\t\r\n=1',
      '\uFEFF=3',
      '\u00a0＠sum',
      '\u200b\u2028－4',
      '＝1',
      '＋9',
      "'=123",
      '−7',
      '=1","=2\r\n=3',
    ]) {
      const check = report({
        plan: {
          ...plan,
          client: value,
          name: value,
          decision: { ...plan.decision, by: value, note: value },
        },
        actual: { ...budget, name: value },
        reasons: [value],
      })
      const [row] = read(check)
      for (const key of [
        'Client',
        'Plan campaign',
        'Export campaign',
        'Reviewer (as entered)',
        'Decision note',
        'Reasons',
      ]) {
        assert(row[key].startsWith("'"), key)
      }
      assert.deepEqual(JSON.parse(proofJson(check, value)).check, check)
    }
  })

  it('retains the exact snapshot and distinguishes the source digest from a signature', () => {
    const check = report(match, { plan: null, actual: budget, reasons: ['No matching campaign'] })
    const before = structuredClone(check)
    const workspaceName = 'Studio "A"\n中央'
    const audit = proofJson(check, workspaceName)
    assert.equal(audit, proofJson(check, workspaceName))
    const data = JSON.parse(audit)
    assert.equal(data.version, 1)
    assert.equal(data.workspaceName, workspaceName)
    assert.equal(data.kind, 'budget-check')
    assert.equal(data.source.algorithm, 'SHA-256')
    assert.equal(data.source.digest, check.digest)
    assert.match(data.source.scope, /uploaded CSV bytes/i)
    assert.match(data.description, /self-reported/)
    assert.match(data.description, /no digital signature/)
    assert.deepEqual(data.check, before)
    assert.equal(checkCsv(check), checkCsv(before))
    assert.deepEqual(check, before)
  })
})
