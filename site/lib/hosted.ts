import 'server-only'
import {
  createCipheriv,
  createDecipheriv,
  createHash,
  createHmac,
  createPrivateKey,
  createPublicKey,
  randomBytes,
  sign,
} from 'node:crypto'
import type { Ad, Campaign, CampaignEvent, Edits, Field, Manifest } from '../components/types'
import { fixture, raceExample } from './assets'
import { session } from './auth'
import { canonical, clearance, settingsFields, text } from './proof'

// Hosted reviews are isolated fictional campaigns. No provider, operator key or
// vault is consulted. A checkpoint is authentic, but its owner can restore or
// fork a whole old checkpoint. It cannot authorize real publisher work.
const approval = 'e4436109fee15ff71771ff80c54fc5d6986dbed3b5fc8346800759d9860ca3cf'
const options = { 'Cache-Control': 'private, no-store' }
const reply = (value: object, status = 200) => Response.json(value, { status, headers: options })
const fail = (status: number, detail: string) => reply({ detail }, status)
const login = () => fail(401, 'Sign in to open this review.')
const unavailable = () => fail(503, 'The example campaign is unavailable. Please try again.')
const missing = () => fail(404, 'This review has expired or belongs to another session.')
const invalid = () => fail(422, 'Check the request fields and revision.')
const digest = (value: string | Buffer) => createHash('sha256').update(value).digest('hex')
const maxRequest = 786432
const fields: Field[] = [...settingsFields, 'creative_sha256', 'copy']
const editable = new Set(['budget_cents', 'copy', 'market', 'ad_account', 'destination'])
type ObjectData = Record<string, unknown>

function derive(account: string, purpose: 'checkpoint' | 'witness') {
  const secret = process.env.SANTA_SESSION_SECRET
  if (!secret || secret.length < 32) throw new Error('Hosted signing is not configured.')
  return createHmac('sha256', secret)
    .update('SantaShield hosted v1\0' + purpose + '\0' + account)
    .digest()
}

function witness(account: string) {
  // RFC 8410 Ed25519 PrivateKeyInfo header followed by the 32-byte seed.
  const key = createPrivateKey({
    key: Buffer.concat([
      Buffer.from('302e020100300506032b657004220420', 'hex'),
      derive(account, 'witness'),
    ]),
    format: 'der',
    type: 'pkcs8',
  })
  const public_key = createPublicKey(key)
    .export({ format: 'der', type: 'spki' })
    .subarray(-32)
    .toString('hex')
  return { key, public_key }
}

function seal(state: Campaign, account: string, expires_at: number) {
  const nonce = randomBytes(12)
  const cipher = createCipheriv('aes-256-gcm', derive(account, 'checkpoint'), nonce)
  cipher.setAAD(Buffer.from(state.session_id))
  const encrypted = cipher.update(JSON.stringify(state), 'utf8')
  const checkpoint = Buffer.concat([
    nonce,
    encrypted,
    cipher.final(),
    cipher.getAuthTag(),
  ]).toString('base64url')
  if (checkpoint.length > maxRequest - 16384)
    return fail(409, 'Review history full. Start a new review.')
  return reply({ ...state, checkpoint, expires_at })
}

function unseal(data: ObjectData, account: string): Campaign | null {
  if (
    typeof data.session_id !== 'string' ||
    !/^[0-9a-f]{32}$/.test(data.session_id) ||
    typeof data.checkpoint !== 'string' ||
    !/^[\w-]+$/.test(data.checkpoint)
  )
    return null
  try {
    const bytes = Buffer.from(data.checkpoint, 'base64url')
    if (bytes.length <= 28 || bytes.toString('base64url') !== data.checkpoint) return null
    const cipher = createDecipheriv(
      'aes-256-gcm',
      derive(account, 'checkpoint'),
      bytes.subarray(0, 12),
    )
    cipher.setAAD(Buffer.from(data.session_id))
    cipher.setAuthTag(bytes.subarray(-16))
    const raw = Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()])
    const state: Campaign = JSON.parse(raw.toString('utf8'))
    return state.session_id === data.session_id && state.manifest.public_key === approval
      ? state
      : null
  } catch {
    return null
  }
}

function proof(state: Campaign, account: string) {
  const {
    publisher_id,
    revision,
    status,
    matched,
    signature_valid,
    manifest,
    approved,
    current,
    changes,
  } = state
  let previous = '0'.repeat(64)
  const events = state.events.map((event, index) => {
    const link = { index: index + 1, previous, event }
    previous = digest(canonical(link))
    return { ...link, hash: previous }
  })
  const payload = {
    kind: 'publisher-proof-v1',
    publisher_id,
    revision,
    status,
    matched,
    signature_valid,
    manifest,
    approved,
    current,
    changes,
    event_count: events.length,
    chain_tip: previous,
  }
  const encoded = canonical(payload)
  const content = encoded + canonical(events)
  if (
    content.includes(state.session_id) ||
    content.includes(account) ||
    /\b(?:xai-|ops_|opsv_|sk-)[A-Za-z0-9_.-]{24,}|-----BEGIN [ A-Z]*PRIVATE KEY-----/.test(content)
  )
    return fail(422, 'Cannot export a review containing credential or session data.')
  const { key, public_key } = witness(account)
  return reply({
    payload,
    events,
    public_key,
    signature: sign(null, Buffer.from(encoded), key).toString('hex'),
  })
}

const details = {
  start: 'Read back a $50,000 budget against the signed $5,000 limit.',
  restore: 'Restored the approved files and settings.',
  edit: 'Read back the publisher edit.',
  activate: 'Verified the saved version again before simulated activation.',
}

function apply(state: Campaign, action: keyof typeof details, values?: Edits) {
  const current = action === 'restore' ? { ...state.approved } : { ...state.current, ...values }
  current.copy_sha256 = digest(current.copy)
  const changes = fields
    .filter((k) => state.approved[k] !== current[k])
    .map((field) => ({ field, approved: state.approved[field], current: current[field] }))
  const status = changes.length ? 'paused' : action === 'activate' ? 'active' : 'ready'
  const revision = state.revision + 1
  const detail =
    details[action] +
    (status === 'paused'
      ? ' Simulation paused.'
      : status === 'ready'
        ? ' Awaiting activation.'
        : '')
  const event: CampaignEvent = {
    revision,
    action,
    status,
    changes,
    changed_fields: changes.map((c) => c.field),
    detail,
    at: new Date().toISOString(),
  }
  const result: Campaign = {
    ...state,
    revision,
    current,
    status,
    changes,
    matched: !changes.length,
    events: [...state.events, event],
  }
  return result
}

async function start() {
  const [raw, copy, launch, creative] = await Promise.all([
    fixture('manifest.json'),
    fixture('copy.txt'),
    fixture('launch.json'),
    fixture('creative.png'),
  ])
  const manifest: Manifest = JSON.parse(raw.toString('utf8'))
  const signed = await clearance(manifest, approval)
  const settings = Object.fromEntries(settingsFields.map((k) => [k, signed[k]]))
  if (
    canonical(settings) !== canonical(JSON.parse(launch.toString('utf8'))) ||
    signed.creative_sha256 !== digest(creative) ||
    signed.copy_sha256 !== digest(copy)
  )
    throw new Error('The example differs from its signed approval.')
  const approved = {
    ...settings,
    creative_sha256: signed.creative_sha256,
    copy_sha256: signed.copy_sha256,
    copy: copy.toString('utf8'),
  } as Ad
  return apply(
    {
      session_id: randomBytes(16).toString('hex'),
      publisher_id: 'SIM-' + randomBytes(6).toString('hex'),
      manifest,
      approved,
      current: approved,
      signature_valid: true,
      matched: true,
      status: 'ready',
      changes: [],
      events: [],
      revision: 0,
    },
    'start',
    { budget_cents: 5_000_000 },
  )
}

function object(value: unknown): value is ObjectData {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function edits(values: unknown): values is Edits {
  if (!object(values) || !Object.keys(values).length) return false
  for (const [name, value] of Object.entries(values)) {
    if (!editable.has(name)) return false
    if (name === 'budget_cents') {
      if (
        typeof value !== 'number' ||
        !Number.isSafeInteger(value) ||
        value < 1 ||
        value > 100_000_000
      )
        return false
      continue
    }
    if (
      !text(value) ||
      !value.trim() ||
      /[\p{C}\p{Z}]/u.test(value.replaceAll(name === 'copy' ? /[ \t\r\n]/g : / /g, ''))
    )
      return false
    if (name === 'copy') {
      if ([...value].length > 500) return false
    } else if (name === 'destination') {
      const authority = /^https:\/\/([^/?#]+)/i.exec(value)?.[1]
      if (
        !authority ||
        /[%@]/.test(authority) ||
        authority.endsWith(':') ||
        /[ \\]/.test(value) ||
        [...value].length > 2048 ||
        !URL.canParse(value) ||
        new URL(value).port === '0'
      )
        return false
    } else if ([...value].length > 128 || value !== value.trim()) return false
  }
  return true
}

// All allowed requests contain only scalar values plus an optional flat values
// object. Count separators outside strings so JSON.parse cannot erase duplicates.
async function parse(request: Request): Promise<ObjectData | null> {
  if (!request.body || Number(request.headers.get('content-length')) > maxRequest) return null
  const reader = request.body.getReader()
  const chunks: Uint8Array[] = []
  let size = 0
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    size += value.length
    if (size > maxRequest) {
      await reader.cancel()
      return null
    }
    chunks.push(value)
  }
  const raw = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(
    Buffer.concat(chunks),
  )
  const parsed: unknown = JSON.parse(raw)
  if (!object(parsed) || Object.keys(parsed).length > 5) return null
  const count =
    Object.keys(parsed).length + (object(parsed.values) ? Object.keys(parsed.values).length : 0)
  const syntax = raw.replace(/"(?:[^"\\]|\\[\s\S])*"/g, '')
  if (/[^{}\s:,\d-]/.test(syntax) || syntax.split(':').length !== count + 1) return null
  return parsed
}

function hasKeys(data: ObjectData, ...keys: string[]) {
  return Object.keys(data).length === keys.length && keys.every((k) => Object.hasOwn(data, k))
}

export async function hostedConfig(): Promise<Response> {
  if (process.env.SANTA_HOSTED !== '1') return unavailable()
  const user = await session()
  if (!user) return login()
  try {
    return reply({
      hosted: true,
      grok: false,
      sealing: false,
      vault_status: 'disabled',
      approval_key: approval,
      witness_key: witness(user.id).public_key,
      audit_key: (await raceExample()).audit_key,
    })
  } catch {
    return unavailable()
  }
}

export async function hostedAction(request: Request, action: string): Promise<Response> {
  if (process.env.SANTA_HOSTED !== '1') return unavailable()
  const user = await session()
  if (!user) return login()
  if (
    request.method !== 'POST' ||
    request.headers.get('x-santashield') !== 'preview' ||
    request.headers.get('content-type')?.split(';')[0] !== 'application/json'
  )
    return fail(403, 'Use the SantaShield review page.')
  if (!['start', 'act', 'sync', 'read', 'proof', 'race'].includes(action))
    return fail(403, 'Live providers are unavailable in this hosted simulation.')
  const data = await parse(request).catch(() => null)
  if (!data) return fail(400, 'Expected a single JSON object.')
  try {
    if (action === 'start') {
      if (!hasKeys(data)) return invalid()
      return seal(await start(), user.id, user.expires)
    }
    if (action === 'race') {
      const example = await raceExample()
      if (data.action === 'run' && hasKeys(data, 'action')) return reply(example.run)
      if (
        (data.action === 'recover' || data.action === 'revoke') &&
        hasKeys(data, 'action', 'pool') &&
        data.pool === example.run.pool
      )
        return reply(example[data.action])
      return invalid()
    }
    const state = unseal(data, user.id)
    if (!state) return missing()
    const keys = ['session_id', 'checkpoint']
    if (action === 'read') return hasKeys(data, ...keys) ? reply(state) : invalid()
    keys.push('revision')
    if (!Number.isSafeInteger(data.revision) || (data.revision as number) < 1) return invalid()
    if (action === 'sync') return hasKeys(data, ...keys) ? reply(state) : invalid()
    if (data.revision !== state.revision)
      return fail(409, 'Another tab changed the ad. Review the latest version.')
    if (action === 'proof') return hasKeys(data, ...keys) ? proof(state, user.id) : invalid()
    if (state.revision >= 128) return fail(409, 'Revision limit reached. Start a new simulation.')
    keys.push('action')
    if (data.action === 'edit') {
      if (!hasKeys(data, ...keys, 'values') || !edits(data.values)) return invalid()
      return seal(apply(state, 'edit', data.values), user.id, user.expires)
    }
    if (!hasKeys(data, ...keys) || (data.action !== 'activate' && data.action !== 'restore'))
      return invalid()
    if (
      data.action === 'activate' &&
      (state.status !== 'ready' || !state.matched || !state.signature_valid)
    )
      return fail(409, 'Restore the approved ad before activation.')
    return seal(apply(state, data.action), user.id, user.expires)
  } catch {
    return unavailable()
  }
}
