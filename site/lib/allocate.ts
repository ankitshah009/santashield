type Candidate = { id: string; cents: number }
type Allocation = { ids: string[]; cents: number; optimal: boolean; upperCents: number }

const byId = (a: Candidate, b: Candidate) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)

function gcd(a: number, b: number) {
  while (b) [a, b] = [b, a % b]
  return a
}

// An internal node decides whether to take the most expensive remaining item.
// A full tree with k places and n items has C(n,k) leaves, hence C(n,k)-1
// splits. This always covers n <= 20, and fixes the work independently of
// price magnitude, processor speed, or wall-clock timing on larger inputs.
const splitLimit = 200_000

function maximize(prices: number[], count: number, cheapest: number, cap: number) {
  const size = prices.length
  let best = cheapest
  let picks = prices.slice(0, count)
  if (!count || count === size || best === cap) return { best, picks, upper: best }

  // gain[n][k] = cost of the k largest minus the k cheapest in prices[0:n].
  // Saturate above the initial slack to keep even intermediate sums exact.
  // These small tables are indexed only by campaign count, never by cents.
  const limit = cap - cheapest + 1
  const gain = Array.from({ length: size + 1 }, () => new Float64Array(count + 1))
  const step = [0]
  const first = [0]
  for (let n = 1; n <= size; n++) {
    const price = prices[n - 1]
    const gap = n === 1 ? 0 : price - prices[n - 2]
    step[n] = gcd(step[n - 1], gap)
    first[n] = gap ? n - 1 : first[n - 1]
    for (let k = 1; k <= Math.min(n, count); k++) {
      const extra = price - prices[k - 1]
      const prev = gain[n - 1][k - 1]
      gain[n][k] = extra > limit - prev ? limit : prev + extra
    }
  }

  let splits = splitLimit
  const taken: number[] = []

  // base includes all fixed picks AND the cheapest k still eligible. Each
  // child starts feasible. Return a proven ceiling for this entire subtree.
  function visit(n: number, k: number, base: number): number {
    const room = cap - base
    while (n > k && k && prices[n - 1] - prices[k - 1] > room) n--
    const extra = gain[n][k]
    if (extra <= room) {
      if (base + extra > best) {
        best = base + extra
        picks = taken.concat(prices.slice(n - k, n))
      }
      return base + extra
    }
    if (base > best) {
      best = base
      picks = taken.concat(prices.slice(0, k))
    }

    // Any k-item sum differs from the cheapest by a multiple of the GCD
    // of adjacent price gaps. extra > room implies at least one nonzero gap.
    const ceiling = cap - (room % step[n])
    if (ceiling <= best || splits === 0) return ceiling
    splits--

    // Visit higher prices first. Equal-priced items are interchangeable,
    // so the skip branch can omit the entire group of this price.
    const price = prices[n - 1]
    taken.push(price)
    const include = visit(n - 1, k - 1, base + (price - prices[k - 1]))
    taken.pop()
    if (best >= ceiling) return ceiling
    if (first[n] < k) return include
    return Math.max(include, visit(first[n], k, base))
  }

  const upper = visit(size, count, cheapest)
  return { best, picks, upper }
}

/**
 * The caller supplies eligible lifetime budgets in a single currency.
 * Count is always maximal subject to the required campaign. For that count
 * the best achievable spend lies in [cents, upperCents] inclusive.
 */
export function allocate(
  candidates: readonly Candidate[],
  remaining: number,
  priorityId?: string,
): Allocation {
  if (!Array.isArray(candidates) || candidates.length > 100)
    throw new RangeError('Choose up to 100 eligible campaigns.')
  if (!Number.isSafeInteger(remaining) || remaining < 0)
    throw new RangeError('Use a nonnegative remaining budget in whole cents.')

  const seen = new Set<string>()
  const pool: Candidate[] = []
  let priority: Candidate | undefined
  for (const row of candidates) {
    const { id, cents } = row ?? {}
    if (typeof id !== 'string' || !id || id.length > 256 || id.trim() !== id || seen.has(id))
      throw new RangeError('Each campaign needs a distinct ID of 1 to 256 characters.')
    if (!Number.isSafeInteger(cents) || cents <= 0)
      throw new RangeError('Use positive campaign budgets in whole cents.')
    seen.add(id)
    if (id === priorityId) priority = { id, cents }
    else pool.push({ id, cents })
  }
  if (priorityId !== undefined && !priority)
    throw new RangeError('Choose a priority campaign from the eligible list.')
  const reserved = priority?.cents ?? 0
  if (reserved > remaining)
    throw new RangeError('The priority campaign exceeds the remaining budget.')
  const cap = remaining - reserved

  pool.sort((a, b) => a.cents - b.cents || byId(a, b))
  let cheapest = 0
  let count = 0
  // No other subset of count + 1 items can be cheaper than this prefix.
  for (const row of pool) {
    if (row.cents > cap - cheapest) break
    cheapest += row.cents
    count++
  }
  const { best, picks, upper } = maximize(
    pool.map((c) => c.cents),
    count,
    cheapest,
    cap,
  )

  // Keep the first best price combination in deterministic traversal order.
  // For repeated prices prefer smaller IDs, regardless of caller ordering.
  const needed = new Map<number, number>()
  for (const price of picks) needed.set(price, (needed.get(price) ?? 0) + 1)
  const ids = priority ? [priority.id] : []
  for (const { id, cents } of pool) {
    const left = needed.get(cents) ?? 0
    if (left) {
      ids.push(id)
      needed.set(cents, left - 1)
    }
  }
  return {
    ids: ids.sort(),
    cents: reserved + best,
    optimal: upper === best,
    upperCents: reserved + upper,
  }
}
