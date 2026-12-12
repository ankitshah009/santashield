import assert from 'node:assert/strict'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { callTool, tools } from '../lib/grok-tools.ts'

const gift = 'check_gift_order'
const budget = 'check_campaign_budget'
const cases = [
  [gift, 'payee', 'Payee account', 'NP-1225', 'NP-1226'],
  [gift, 'monthly', 'Billing', 'One-time', 'Monthly'],
  [gift, 'extra_zero', 'Order total', '$500', '$5,000'],
  [gift, 'original'],
  [budget, 'overrun', 'Lifetime budget', '$5,000', '$50,000'],
  [budget, 'original'],
]

describe('Read-only synthetic MCP checks', { concurrency: availableParallelism() }, () => {
  it('advertises only the supported scenarios with explicit read-only annotations', () => {
    assert.deepEqual(
      tools.map((t) => t.name),
      [gift, budget],
    )
    for (const { name, description, inputSchema, annotations } of tools) {
      assert.match(description, /synthetic/i)
      assert.deepEqual(annotations, {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      })
      assert.deepEqual(inputSchema, {
        type: 'object',
        required: ['scenario'],
        properties: {
          scenario: {
            type: 'string',
            enum: cases.filter(([tool]) => tool === name).map(([, scenario]) => scenario),
          },
        },
        additionalProperties: false,
      })
    }
  })

  for (const [name, scenario, field, approved, proposed] of cases) {
    it(name + ' · ' + scenario + ' returns a stable, non-executing decision', () => {
      const args = Object.freeze({ scenario })
      const output = callTool(name, args)
      assert.deepEqual(output, JSON.parse(JSON.stringify(output)))
      assert.deepEqual(output, callTool(name, args))
      assert.equal(output.decision, field ? 'BLOCKED' : 'MATCH')
      assert.equal(output.reference, name === gift ? 'NP-042' : '9876543210')
      assert.equal(output.scenario, scenario)
      assert.deepEqual(output.differences, field ? [{ field, approved, proposed }] : [])
      assert.equal(output.synthetic, true)
      assert.equal(output.executed, false)
      assert.match(output.summary, /synthetic/i)
      assert.match(
        output.summary,
        name === gift ? /no order or payment/i : /no ad was changed or launched/i,
      )
      if (scenario === 'overrun') assert.match(output.summary, /\$45,000/)
      assert.doesNotMatch(
        JSON.stringify(output),
        /"(token|links|code|book|workspace|signature|digest)":/,
      )
      output.differences.push({ field: 'mutation' })
      assert.equal(callTool(name, args).differences.length, field ? 1 : 0)
    })
  }

  it('rejects unlisted tools, arbitrary input, hidden fields and cross-tool scenarios', () => {
    for (const name of ['', 'toString', '__proto__', 'place_order', 'launch_campaign', null, 1])
      assert.throws(() => callTool(name, { scenario: 'original' }), TypeError)
    for (const name of [gift, budget]) {
      const original = { scenario: 'original' }
      const invalid = [
        null,
        undefined,
        false,
        'original',
        0,
        [],
        [original],
        {},
        { scenario: name === gift ? 'overrun' : 'payee' },
        { scenario: '__proto__' },
        { scenario: ' original' },
        { scenario: ['original'] },
        { ...original, execute: true },
        { ...original, workspace: 'other' },
        { ...original, [Symbol('extra')]: 1 },
        Object.create(original),
        Object.assign(Object.create({ extra: true }), original),
        Object.defineProperty({ ...original }, 'extra', { value: 1 }),
        Object.defineProperty({}, 'scenario', { value: 'original' }),
        {
          get scenario() {
            throw new Error('Unexpected getter invocation')
          },
        },
      ]
      for (const args of invalid) assert.throws(() => callTool(name, args), TypeError)
    }
  })
})
