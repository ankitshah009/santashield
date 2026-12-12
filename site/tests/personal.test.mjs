import assert from 'node:assert/strict'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { approved, comparePurchase } from '../lib/personal.ts'

const order = {
  supplier: 'Evergreen Toys',
  account: 'NP-1225',
  quantity: 100,
  amountCents: 50_000,
  currency: 'USD',
  recurring: false,
}

describe('NP-042 checkout', { concurrency: availableParallelism() }, () => {
  it('accepts the exact frozen approval without changing either object', () => {
    assert.deepEqual(approved, order)
    assert.ok(Object.isFrozen(approved))
    assert.deepEqual(comparePurchase(Object.freeze({ ...order })), [])
    assert.deepEqual(comparePurchase(approved), [])
  })

  for (const [field, replacement] of Object.entries({
    supplier: 'Evergreen toys',
    account: 'NP-1226',
    quantity: 101,
    amountCents: 50_001,
    currency: 'CAD',
    recurring: true,
  })) {
    it(`detects a change to ${field} in isolation`, () => {
      assert.deepEqual(comparePurchase({ ...order, [field]: replacement }), [field])
    })
  }

  it('returns every difference in approval order, including a lower price', () => {
    const actual = Object.freeze({
      recurring: true,
      currency: 'EUR',
      amountCents: 49_999,
      quantity: 99,
      account: 'NP-1226',
      supplier: 'Evergreen Toys ',
    })
    assert.deepEqual(comparePurchase(actual), Object.keys(order))
    assert.deepEqual(comparePurchase(order), [])
  })

  for (const field of ['quantity', 'amountCents']) {
    it(`rejects non-positive, imprecise and non-numeric ${field}`, () => {
      for (const value of [
        0,
        -1,
        50_000.01,
        Number.MAX_SAFE_INTEGER + 1,
        NaN,
        Infinity,
        -Infinity,
        String(order[field]),
        true,
        null,
      ]) {
        assert.throws(() => comparePurchase({ ...order, [field]: value }), TypeError)
      }
      assert.deepEqual(comparePurchase({ ...order, [field]: Number.MAX_SAFE_INTEGER }), [field])
    })
  }

  it('rejects malformed labels, currencies and recurring flags without coercion', () => {
    for (const patch of [
      { supplier: '  ' },
      { supplier: '\ud800' },
      { supplier: 1 },
      { account: null },
      { account: '' },
      { account: 'NP-1225\n' },
      { currency: 'US' },
      { currency: 'usd' },
      { currency: ['USD'] },
      { recurring: 0 },
      { recurring: 'false' },
      { recurring: undefined },
    ]) {
      assert.throws(() => comparePurchase({ ...order, ...patch }), TypeError)
    }
  })

  it('rejects incomplete, extra, inherited and computed fields', () => {
    const incomplete = { ...order }
    delete incomplete.recurring
    for (const actual of [
      null,
      undefined,
      [],
      'NP-042',
      incomplete,
      Object.create(order),
      { ...order, fee: 1 },
      { ...order, [Symbol()]: false },
      { ...incomplete, fee: 1 },
      {
        ...order,
        get recurring() {
          throw new Error('Unexpected getter call')
        },
      },
    ]) {
      assert.throws(() => comparePurchase(actual), TypeError)
    }
  })
})
