// Both pins must come from outside the proof. A valid proof can document a pause.
const encoder = new TextEncoder()
export const settingsFields = [
  'platform',
  'market',
  'destination',
  'ad_account',
  'budget_cents',
  'currency',
  'evaluation_id',
] as const
export const hashes = ['creative_sha256', 'copy_sha256'] as const
const fields = [...settingsFields, 'creative_sha256', 'copy']
const signedFields = [...settingsFields, ...hashes] as const
export const payloadFields = [...signedFields, 'kind', 'verdict', 'signed_at']
export const envelope = ['public_key', 'signature', 'payload']
type Data = Record<string, unknown>
export type Settings = Record<Exclude<(typeof settingsFields)[number], 'budget_cents'>, string> & {
  budget_cents: number
}
type Scope = Settings & Record<(typeof hashes)[number], string>

export function check(value: unknown): asserts value {
  if (!value) throw new Error('Invalid publisher evidence')
}

export function exact(value: unknown, keys: readonly string[]): asserts value is Data {
  check(value && typeof value === 'object' && !Array.isArray(value))
  check(Object.keys(value).length === keys.length && keys.every((k) => Object.hasOwn(value, k)))
}

function list(value: unknown): asserts value is unknown[] {
  check(Array.isArray(value) && Object.keys(value).length === value.length)
}

export function text(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0 && !/[\ud800-\udfff]/u.test(value)
}

function positive(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}

function hex(value: unknown, size: number) {
  check(typeof value === 'string' && value.length === size * 2 && /^[a-f0-9]+$/i.test(value))
  return value.toLowerCase()
}

function decode(value: string) {
  const bytes = new Uint8Array(value.length / 2)
  for (let i = 0; i < bytes.length; i++) bytes[i] = parseInt(value.slice(i * 2, i * 2 + 2), 16)
  return bytes
}

// Match Python's sorted compact JSON, including escaped UTF-16 surrogate pairs.
export function canonical(value: unknown) {
  return JSON.stringify(value, (_, item: unknown) => {
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      const entries = item as Data
      return Object.fromEntries(
        Object.keys(entries)
          .sort()
          .map((k) => [k, entries[k]]),
      )
    }
    return item
  }).replace(/[\u007f-\uffff]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'))
}

export async function sha256(data: ArrayBuffer) {
  const digest = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

export async function signed(receipt: Data, pin: string) {
  check(hex(receipt.public_key, 32) === pin)
  const signature = decode(hex(receipt.signature, 64))
  const key = await crypto.subtle.importKey('raw', decode(pin), 'Ed25519', false, ['verify'])
  check(
    await crypto.subtle.verify('Ed25519', key, signature, encoder.encode(canonical(receipt.payload))),
  )
}

export function utc(value: unknown): asserts value is string {
  check(text(value) && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value))
  check(!value.startsWith('0000') && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19))
}

export function validateSettings(value: Data): asserts value is Data & Settings {
  check(positive(value.budget_cents))
  check(settingsFields.every((k) => k === 'budget_cents' || text(value[k])))
}

export async function clearance(manifest: unknown, pin: string): Promise<Scope> {
  exact(manifest, envelope)
  const p = manifest.payload
  exact(p, payloadFields)
  validateSettings(p)
  check(p.kind === 'ad-clearance-v1' && p.verdict === 'pass' && p.currency === 'USD')
  for (const k of hashes) check(hex(p[k], 32) === p[k])
  utc(p.signed_at)
  for (const name of [p.platform, p.market, p.ad_account, p.evaluation_id]) {
    check(
      [...name].length <= 128 && name === name.trim() && !/[\p{C}\p{Z}]/u.test(name.replaceAll(' ', '')),
    )
  }
  const authority = /^https:\/\/([^/?#]+)/i.exec(p.destination)?.[1]
  check(authority && !/[%@]/.test(authority) && !authority.endsWith(':'))
  check([...p.destination].length <= 2048 && !/[\p{C}\p{Z}\\]/u.test(p.destination))
  const url = new URL(p.destination)
  check(url.hostname && url.port !== '0')
  await signed(manifest, hex(pin, 32))
  return p as Data & Scope
}

async function ad(value: Data) {
  validateSettings(value)
  check(text(value.copy) && hex(value.creative_sha256, 32) === value.creative_sha256)
  check((await sha256(encoder.encode(value.copy).buffer)) === value.copy_sha256)
}

function changes(entries: unknown, approved: Data) {
  list(entries)
  const names: string[] = []
  for (const entry of entries) {
    exact(entry, ['field', 'approved', 'current'])
    const { field, current } = entry
    check(text(field) && fields.includes(field) && !names.includes(field))
    check(entry.approved === approved[field] && current !== approved[field])
    check(field === 'budget_cents' ? positive(current) : text(current))
    names.push(field)
  }
  return names
}

async function history(links: unknown[], payload: Data, approved: Data) {
  let previous = '0'.repeat(64)
  let status: unknown
  let lastChanges: unknown
  for (const [i, link] of links.entries()) {
    exact(link, ['index', 'previous', 'event', 'hash'])
    const { index, event } = link
    check(index === i + 1 && link.previous === previous)
    exact(event, ['revision', 'action', 'status', 'changed_fields', 'detail', 'changes', 'at'])
    check(event.revision === index && text(event.detail) && event.detail.trim())
    utc(event.at)
    const { action, changed_fields: changedFields } = event
    check(text(action) && ['start', 'edit', 'restore', 'activate', 'drift'].includes(action))
    check((action === 'start') === (index === 1))
    const names = changes(event.changes, approved)
    list(changedFields)
    check(names.length === changedFields.length && names.every((k, j) => changedFields[j] === k))
    if (action === 'activate') {
      check(status === 'ready' && !names.length && event.status === 'active')
    } else {
      check(action !== 'restore' || !names.length)
      check(event.status === (names.length ? 'paused' : 'ready'))
    }
    lastChanges = event.changes
    status = event.status
    previous = await sha256(encoder.encode(canonical({ index, previous, event })).buffer)
    check(previous === link.hash)
  }
  check(previous === payload.chain_tip && status === payload.status)
  check(canonical(lastChanges) === canonical(payload.changes))
}

export async function checkBundle(
  bundle: unknown,
  witnessHex: string,
  approvalHex: string,
): Promise<boolean> {
  try {
    const witnessPin = hex(witnessHex, 32)
    const approvalPin = hex(approvalHex, 32)
    check(witnessPin !== approvalPin)
    const snapshot: unknown = structuredClone(bundle)
    exact(snapshot, [...envelope, 'events'])
    check(snapshot.public_key === witnessPin && hex(snapshot.signature, 64) === snapshot.signature)
    const { payload: p, events } = snapshot
    exact(p, [
      'kind',
      'publisher_id',
      'revision',
      'status',
      'matched',
      'signature_valid',
      'manifest',
      'approved',
      'current',
      'changes',
      'event_count',
      'chain_tip',
    ])
    check(p.kind === 'publisher-proof-v1' && p.signature_valid === true)
    check(text(p.publisher_id) && p.publisher_id.trim())
    list(events)
    check(events.length > 0 && events.length === p.revision && p.event_count === p.revision)
    const { approved, current, changes: recorded } = p
    exact(approved, [...fields, 'copy_sha256'])
    exact(current, [...fields, 'copy_sha256'])
    const changed = fields.filter((k) => approved[k] !== current[k])
    changes(recorded, approved)
    check(p.matched === (changed.length === 0))
    const expected = changed.map((field) => ({
      field,
      approved: approved[field],
      current: current[field],
    }))
    check(canonical(recorded) === canonical(expected))
    const [original] = await Promise.all([
      clearance(p.manifest, approvalPin),
      signed(snapshot, witnessPin),
      ad(approved),
      ad(current),
      history(events, p, approved),
    ])
    return signedFields.every((k) => original[k] === approved[k])
  } catch {
    return false
  }
}
