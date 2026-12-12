import assert from 'node:assert/strict'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { Worker, isMainThread, workerData } from 'node:worker_threads'
import { allocate } from '../lib/allocate.ts'

const max = Number.MAX_SAFE_INTEGER
const rows = (...prices) => prices.map((cents, i) => ({ id: 'c' + i, cents }))
const exact = (ids, cents) => ({ ids, cents, optimal: true, upperCents: cents })
const total = (items) => items.reduce((sum, item) => sum + BigInt(item.cents), 0n)
const generator = (seed) => () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0)

// Independent exhaustive oracle using BigInt, including subsets whose cost
// would overflow safe JS numbers. No sorting, price grouping or bound logic.
function exhaustive(items, cap, priority) {
  let count = -1
  let amount = 0n
  const limit = BigInt(cap)
  function search(i, size, cost) {
    if (i === items.length) {
      if (cost <= limit && (size > count || (size === count && cost > amount))) {
        count = size
        amount = cost
      }
      return
    }
    if (items[i].id !== priority) search(i + 1, size, cost)
    search(i + 1, size + 1, cost + BigInt(items[i].cents))
  }
  search(0, 0, 0n)
  return { count, cents: Number(amount) }
}

function checkFeasible(items, cap, priority) {
  const answer = allocate(items, cap, priority)
  const selected = items.filter((row) => answer.ids.includes(row.id))
  assert.deepEqual(answer.ids, selected.map((row) => row.id).sort())
  if (priority !== undefined) assert.ok(answer.ids.includes(priority))
  assert.equal(total(selected), BigInt(answer.cents))
  assert.ok(Number.isSafeInteger(answer.cents))
  assert.ok(Number.isSafeInteger(answer.upperCents))
  assert.ok(0 <= answer.cents && answer.cents <= answer.upperCents && answer.upperCents <= cap)
  assert.equal(answer.optimal, answer.cents === answer.upperCents)
  assert.deepEqual(allocate([...items].reverse(), cap, priority), answer)
  return answer
}

function checkExact(items, cap, priority) {
  const answer = checkFeasible(items, cap, priority)
  const truth = exhaustive(items, cap, priority)
  assert.equal(answer.ids.length, truth.count)
  assert.equal(answer.cents, truth.cents)
  assert.equal(answer.optimal, true)
}

const samples = 2048
const workers = Math.min(availableParallelism(), samples)
function checkShard(index) {
  for (let seed = index; seed < samples; seed += workers) {
    const rand = generator(seed + 101)
    const size = 1 + (seed % 14)
    const mode = Math.floor(seed / 14) % 7
    const amounts = Array.from({ length: size }, () => {
      if (mode === 0) return 1 + (rand() % 6) // repeated amounts
      if (mode === 1) return 1 + (rand() % 1000) * 25 // common price gap
      if (mode === 2) return max - rand() // sums cross the safe integer boundary
      if (mode === 3) return rand() * 1_000_000 + 1
      return 1 + (rand() % 10000)
    })
    const items = rows(...amounts)
    const chosen = seed % 3 ? undefined : items[rand() % size]
    const affordable = Math.min(Number(total(items)), max)
    const cap = Math.max(chosen?.cents ?? 0, Math.floor((rand() / 2 ** 32) * affordable))
    try {
      checkExact(items, cap, chosen?.id)
    } catch (error) {
      error.message = 'Sample seed ' + seed + '. ' + error.message
      throw error
    }
  }
}

function runShard(index) {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL(import.meta.url), { workerData: { index } })
    worker.once('error', reject)
    worker.once('exit', (code) =>
      code ? reject(new Error('Worker exited with ' + code)) : resolve(),
    )
  })
}

if (!isMainThread) {
  checkShard(workerData.index)
} else {
  describe('Whole-campaign budget allocation', { concurrency: availableParallelism() }, () => {
    it('maximizes count before spend and improves the cheapest feasible subset', () => {
      assert.deepEqual(allocate(rows(2, 2, 2, 7), 7), exact(['c0', 'c1', 'c2'], 6))
      assert.deepEqual(allocate(rows(4, 5, 6, 9, 10), 14), exact(['c0', 'c4'], 14))
      assert.deepEqual(allocate(rows(2, 3, 4, 5, 5, 6), 18), exact(['c0', 'c3', 'c4', 'c5'], 18))
    })
    it('reserves the priority and never substitutes another same-cost ID', () => {
      assert.deepEqual(allocate(rows(2, 2, 2, 7), 7, 'c3'), exact(['c3'], 7))
      assert.deepEqual(allocate(rows(2, 2, 2, 7), 4, 'c2'), exact(['c0', 'c2'], 4))
      assert.deepEqual(allocate(rows(2, 2, 5, 7), 12, 'c2'), exact(['c0', 'c1', 'c2'], 9))
    })
    it('handles empty, zero capacity, unaffordable, and all-affordable sets', () => {
      assert.deepEqual(allocate([], 25), exact([], 0))
      assert.deepEqual(allocate(rows(12), 0), exact([], 0))
      assert.deepEqual(allocate(rows(18, 27, 50), 16), exact([], 0))
      assert.deepEqual(allocate(rows(9, 2, 8), 100), exact(['c0', 'c1', 'c2'], 19))
    })
    it('breaks equal-price ties by ID and leaves caller data untouched', () => {
      const items = Object.freeze(['z', 'a', 'd', 'b'].map((id) => Object.freeze({ id, cents: 7 })))
      assert.deepEqual(allocate(items, 15), exact(['a', 'b'], 14))
      assert.deepEqual(allocate(items, 15, 'd'), exact(['a', 'd'], 14))
      assert.deepEqual(allocate(rows(4, 5, 7, 7), 11), exact(['c0', 'c2'], 11))
    })
    it('preserves integer precision even if the sum of available budgets exceeds MAX_SAFE_INTEGER', () => {
      checkExact(rows(max, max - 3, max - 1, 3, 4), max)
      checkExact(rows(max - 9, max - 7, max, 3, 4, 5), max, 'c0')
      checkExact(rows(4, 5, 7, max, max - 4, max - 5), max, 'c2')
      checkExact(rows(max - 3, max - 1, max), max - 1)
      checkExact(rows(2, 3, max - 4, max - 2, max), max - 1)
      assert.deepEqual(allocate(rows(max, max, max), max), exact(['c0'], max))
    })
    it('rejects malformed campaigns, duplicates, oversized sets and invalid priorities', () => {
      for (const items of [null, {}, 'list', [null], new Array(10), rows(...Array(101).fill(1))])
        assert.throws(() => allocate(items, 100), RangeError)
      for (const id of ['', ' ', ' oversized ', 'x'.repeat(257), null, 1, undefined])
        assert.throws(() => allocate([{ id, cents: 20 }], 10), RangeError)
      assert.throws(() => allocate([...rows(3), ...rows(15)], 10), /distinct/)
      assert.throws(() => allocate([], 10, 'c0'), /priority/)
      assert.throws(() => allocate(rows(5), 12, ''), /priority/)
      assert.throws(() => allocate(rows(5), 12, 'missing'), /priority/)
      assert.throws(() => allocate(rows(2, 5), 4, 'c1'), /exceeds/)
      assert.throws(() => allocate(rows(0), 0), RangeError)
      for (const n of [NaN, Infinity, -Infinity, -1, 1.001, max + 1, null, '5', 1n]) {
        assert.throws(() => allocate(rows(8, n), 2), RangeError)
        assert.throws(() => allocate(rows(1), n), RangeError)
      }
    })
    it('agrees with exhaustive BigInt enumeration on 2,048 reproducible cases', async () => {
      await Promise.all(Array.from({ length: workers }, (_, i) => runShard(i)))
    })
    it('matches all 2^20 subsets at the guaranteed exact boundary', () => {
      const rand = generator(314)
      const items = rows(
        ...Array.from({ length: 20 }, () => 10_000_000_000 + (rand() % 100_000_000)),
      )
      checkExact(items, 100_500_000_000)
    })
    it('certifies a non-tight cap with 100 repeated and uneven amounts', () => {
      const flat = rows(...Array(100).fill(99))
      const result = checkFeasible(flat, 70 * 99 + 44)
      assert.equal(result.ids.length, 70)
      assert.equal(result.upperCents, 70 * 99)
      const stepped = rows(...Array.from({ length: 100 }, (_, i) => 10_001 + 20 * i))
      const answer = checkFeasible(stepped, 50 * 10_001 + 20 * 1500 + 17)
      assert.equal(answer.ids.length, 50)
      assert.equal(answer.upperCents, 50 * 10_001 + 20 * 1500)
      assert.ok(answer.optimal)
    })
    it('reports an honest interval on a hard 100-campaign instance', (t) => {
      const rand = generator(19)
      const items = rows(
        ...Array.from({ length: 100 }, () => 10_000_000_000 + (rand() % 100_000_000)),
      )
      // We know the optimum by construction: the first 50 fill the cap
      // exactly, and every 51 campaigns cost more than the cap.
      const cap = Number(total(items.slice(0, 50)))
      const start = performance.now()
      const result = checkFeasible(items, cap)
      const elapsed = performance.now() - start
      t.diagnostic('Two hard allocations completed in ' + Math.round(elapsed) + ' ms')
      assert.ok(elapsed < 5000, 'Search exceeded the runaway regression threshold')
      assert.equal(result.ids.length, 50)
      assert.equal(result.upperCents, cap)
      assert.equal(result.optimal, false)
      assert.ok(result.cents < cap)
      const required = checkFeasible(items, cap, 'c13')
      assert.equal(required.ids.length, 50)
      assert.equal(required.upperCents, cap)

      // Fixed-count totals on this scaled instance are multiples of 101.
      // Even with the work budget exhausted, the upper bound can exclude
      // the last 100 cents of capacity.
      const scaled = rows(...items.map(({ cents }) => cents * 101))
      const rounded = checkFeasible(scaled, cap * 101 + 100)
      assert.equal(rounded.ids.length, 50)
      assert.equal(rounded.upperCents, cap * 101)
    })
  })
}
