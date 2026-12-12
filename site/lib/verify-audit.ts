import { canonical, check, envelope, exact, signed } from './proof.ts'
import { replayAudit, type ReleaseBook } from './release-replay.ts'
import type { ReleaseView } from './release-types'

type Data = Record<string, unknown>
type Verified = {
  book: ReleaseView
  at: string
  workspaceHash: string
  tip: string
  eventCount: number
  sources: Record<string, string>
}
type Snapshot = { result: Verified; events: ReleaseBook['events'] }
const limit = 4 * 1024 * 1024
const hex = /^[0-9a-f]{64}$/
const unpaired = /[\ud800-\udfff]/u

function memberCount(value: unknown): number {
  if (typeof value === 'string') check(!unpaired.test(value))
  if (typeof value === 'number') check(Number.isSafeInteger(value))
  if (!value || typeof value !== 'object') return 0
  let count = 0
  for (const [key, child] of Object.entries(value)) {
    check(!unpaired.test(key))
    if (!Array.isArray(value)) count++
    count += memberCount(child)
  }
  return count
}

// Count field delimiters before JSON.parse can collapse duplicate names, including
// escaped aliases. Reject non-integer syntax before a parser can round the value.
function parse(input: ArrayBuffer): Data {
  const raw = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(input)
  let quoted = false,
    members = 0,
    depth = 0,
    separators = 0
  for (let i = 0; i < raw.length; i++) {
    const c = raw[i]
    if (quoted && c === '\\') i++
    else if (c === '"') quoted = !quoted
    else if (!quoted) {
      // The deepest valid object is evidence, inside a maximum of 301 events.
      if (c === '{' || c === '[') check(++depth <= 5)
      else if (c === '}' || c === ']') check(--depth >= 0)
      else if (c === ':') members++
      else if (c === ',') check(++separators <= 10_000)
      else if (c === '-' || c === '.' || ((c === 'e' || c === 'E') && /\d/.test(raw[i - 1])))
        check(false)
    }
  }
  const data: unknown = JSON.parse(raw)
  check(memberCount(data) === members)
  exact(data, envelope)
  check(typeof data.public_key === 'string' && hex.test(data.public_key))
  check(typeof data.signature === 'string' && /^[0-9a-f]{128}$/.test(data.signature))
  const payload = data.payload
  exact(payload, [
    'kind',
    'workspaceHash',
    'at',
    'events',
    'tip',
    'reservedCents',
    'uncertainCents',
    'confirmedCents',
    'remainingCents',
  ])
  check(payload.kind === 'santashield-release-v1')
  check(typeof payload.workspaceHash === 'string' && hex.test(payload.workspaceHash))
  check(typeof payload.tip === 'string' && hex.test(payload.tip))
  check(typeof payload.at === 'string' && payload.at.length === 24)
  check(
    ['reservedCents', 'uncertainCents', 'confirmedCents', 'remainingCents'].every(
      (key) => typeof payload[key] === 'number',
    ),
  )
  check(Array.isArray(payload.events) && payload.events.length >= 1 && payload.events.length <= 301)
  // Bound work before canonical() expands non-ASCII characters for signature verification.
  check(
    new TextEncoder().encode(JSON.stringify({ events: payload.events })).byteLength <= 768 * 1024,
  )
  return data
}

async function inspect(input: ArrayBuffer, pin: string, label: string): Promise<Snapshot> {
  if (!(input instanceof ArrayBuffer) || !input.byteLength || input.byteLength > limit)
    throw new Error('Choose a nonempty ' + label + ' audit file up to 4 MiB.')
  let document: Data
  try {
    document = parse(input)
  } catch {
    throw new Error(
      'The ' + label + ' file is not a valid release audit. Use the original JSON export.',
    )
  }
  if (document.public_key !== pin)
    throw new Error('The ' + label + ' audit uses a different signing key.')
  try {
    await signed(document, pin)
  } catch (error) {
    if (
      !globalThis.crypto?.subtle ||
      (error instanceof Error && error.name === 'NotSupportedError')
    )
      throw new Error('Use a browser with Ed25519 support over HTTPS.')
    throw new Error('The ' + label + ' audit signature is invalid.')
  }
  try {
    const payload = document.payload as Data
    const book = await replayAudit(payload)
    const { at, workspaceHash } = payload
    check(typeof at === 'string' && typeof workspaceHash === 'string')
    const events = payload.events as ReleaseBook['events']
    const sources: Record<string, string> = {}
    for (const event of events) {
      if (event.action !== 'reserve') continue
      check(event.evidence)
      sources[event.checkId] = event.evidence.digest
    }
    return {
      events,
      result: { book, at, workspaceHash, tip: book.tip, eventCount: book.eventCount, sources },
    }
  } catch {
    throw new Error('The ' + label + ' audit has an inconsistent ledger or balance.')
  }
}

/** Both inputs stay in this browser. The trusted issuer key must come from outside the files. */
export async function verifyAudit(
  input: ArrayBuffer,
  pin: string,
  previous?: ArrayBuffer,
): Promise<Verified> {
  if (typeof pin !== 'string' || !hex.test(pin))
    throw new Error('Enter the trusted 64-character lowercase hexadecimal public key.')
  const [current, earlier] = await Promise.all([
    inspect(input, pin, 'current'),
    previous === undefined ? undefined : inspect(previous, pin, 'previous'),
  ])
  if (earlier) {
    if (current.result.workspaceHash !== earlier.result.workspaceHash)
      throw new Error('The audits belong to different workspaces.')
    const length = earlier.events.length
    if (earlier.result.at > current.result.at || length > current.events.length)
      throw new Error('The current audit is older or shorter than the previous audit.')
    if (canonical(earlier.events) !== canonical(current.events.slice(0, length)))
      throw new Error('The current audit changes events in the previous audit.')
    // Replay validated these timestamps as UTC with exactly three fractional digits.
    if (length < current.events.length && current.events[length].at < earlier.result.at)
      throw new Error('A new event predates the previous audit.')
  }
  return current.result
}
