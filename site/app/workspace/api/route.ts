import { createHash } from 'node:crypto'
import { NextResponse } from 'next/server'
import { BudgetImportError, parseBudgets } from '../../../lib/budget-import'
import {
  confirmsCurrentAccess,
  currentRegisterId,
  guestAddress,
  newAccess,
  registerId,
  reserveWorkspace,
  setRegisterCookie,
} from '../../../lib/register-auth'
import {
  addCampaign,
  decide,
  newRegister,
  reconcile,
  reissue,
  releaseInputs,
  RegisterError,
  revoke,
  viewApproval,
  viewRegister,
  type Register,
} from '../../../lib/register-engine'
import {
  readRegister,
  registerReady,
  RegisterConflict,
  writeRegister,
} from '../../../lib/register-store'
import type { Action, Reply } from '../../../lib/register-types'
import { applyRelease, auditPayload, ReleaseError } from '../../../lib/release-engine'
import { signRelease } from '../../../lib/release-proof'
import type { ReleaseAction } from '../../../lib/release-types'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const csvLimit = 512 * 1024
// CSV quotes and line breaks can double in size inside a JSON string.
const maxBody = 2 * csvLimit + 4096
const maxBook = 768 * 1024
const maxReply = 4 * 1024 * 1024
const responseHeaders = {
  'Content-Type': 'application/json',
  'Cache-Control': 'private, no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
}
function reply(data: Reply, status = 200) {
  const body = JSON.stringify(data)
  if (Buffer.byteLength(body) > maxReply)
    throw new RegisterError('The workspace response exceeds the export limit.', 413)
  return new NextResponse(body, { status, headers: responseHeaders })
}
const fail = (status: number, error: string) => reply({ error }, status)
const guestUnavailable = () => fail(404, 'This approval link is unavailable or has expired.')
const loginRequired = () => fail(401, 'Open your workspace with its access code.')
const unavailable = () => fail(503, 'Workspace storage is unavailable. Try again shortly.')
const invalid = () => fail(400, 'Check the request fields and try again.')

function validOrigin(request: Request) {
  const headers = request.headers
  const host = headers.get('host') ?? ''
  const local = /^(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/.test(host)
  const site = headers.get('sec-fetch-site')
  return Boolean(
    host &&
    (local || /^[a-z0-9.-]+$/i.test(host)) &&
    request.method === 'POST' &&
    headers.get('origin') === (local ? 'http://' : 'https://') + host &&
    (!site || site === 'same-origin') &&
    headers.get('x-santashield') === 'workspace' &&
    headers.get('content-type')?.split(';')[0] === 'application/json' &&
    !headers.has('content-encoding') &&
    !new URL(request.url).search,
  )
}

type Data = Record<string, unknown>
function object(value: unknown): value is Data {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function identifier(value: unknown) {
  return typeof value === 'string' && /^[0-9a-f]{32}$/.test(value)
}

function outerShape(body: Data): body is Data & Action {
  const fields = (...keys: string[]) =>
    Object.keys(body).length === keys.length + 1 && keys.every((key) => Object.hasOwn(body, key))
  switch (body.action) {
    case 'create':
      return fields('name') && typeof body.name === 'string'
    case 'erase':
    case 'login':
      return fields('code') && typeof body.code === 'string'
    case 'logout':
    case 'load':
    case 'audit':
      return fields()
    case 'setLimit':
      return (
        fields('requestId', 'client', 'currency', 'limitCents') &&
        identifier(body.requestId) &&
        typeof body.client === 'string' &&
        typeof body.currency === 'string' &&
        Number.isSafeInteger(body.limitCents)
      )
    case 'reserve':
      return (
        fields('requestId', 'campaignId', 'checkId') &&
        identifier(body.requestId) &&
        identifier(body.campaignId) &&
        identifier(body.checkId)
      )
    case 'dispatch':
    case 'cancel':
      return (
        fields('requestId', 'reservationId') &&
        identifier(body.requestId) &&
        identifier(body.reservationId)
      )
    case 'settle':
      return (
        fields('requestId', 'reservationId', 'outcome', 'reference') &&
        identifier(body.requestId) &&
        identifier(body.reservationId) &&
        (body.outcome === 'confirmed' || body.outcome === 'failed') &&
        typeof body.reference === 'string'
      )
    case 'revoke':
    case 'reissue':
      return fields('id') && identifier(body.id)
    case 'add':
      return fields('plan') && object(body.plan)
    case 'preview':
      return fields('workspaceId', 'id', 'token')
    case 'decide':
      return fields('workspaceId', 'id', 'token', 'decision') && object(body.decision)
    case 'compare':
      return (
        typeof body.csv === 'string' &&
        Object.keys(body).every((key) =>
          ['action', 'csv', 'accountId', 'currency'].includes(key),
        ) &&
        (body.accountId === undefined || typeof body.accountId === 'string') &&
        (body.currency === undefined || typeof body.currency === 'string')
      )
    default:
      return false
  }
}

// Allowed inputs have only two levels of fields, with text or integral leaves.
// Count keys before decoding, including escaped aliases that JSON.parse merges.
function decode(raw: string): Action | null {
  let quoted = false
  let members = 0
  let depth = 0
  for (let i = 0; i < raw.length; i++) {
    const char = raw[i]
    if (quoted && char === '\\') {
      i++
      continue
    }
    if (char === '"') {
      quoted = !quoted
      continue
    }
    if (quoted) continue
    if (char === '{') {
      if (++depth > 2) return null
    } else if (char === '}') depth--
    else if (char === ':') {
      if (++members > 32) return null
    } else if (!'0123456789-, \t\r\n'.includes(char)) return null
  }
  const data: unknown = JSON.parse(raw)
  if (!object(data)) return null
  let unique = Object.keys(data).length
  function scalar(value: unknown) {
    return typeof value === 'string' ? !/[\ud800-\udfff]/u.test(value) : Number.isSafeInteger(value)
  }
  for (const value of Object.values(data)) {
    if (object(value)) {
      const nested = Object.values(value)
      unique += nested.length
      if (!nested.every(scalar)) return null
    } else if (!scalar(value)) return null
  }
  if (members !== unique || !outerShape(data)) return null
  return data
}

async function readAction(request: Request): Promise<Action | 413 | null> {
  const length = request.headers.get('content-length')
  if (length !== null && (!/^\d{1,7}$/.test(length) || Number(length) > maxBody)) return 413
  const reader = request.body?.getReader()
  if (!reader) return null
  const chunks: Uint8Array[] = []
  let size = 0
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    size += value.byteLength
    if (size > maxBody) {
      await reader.cancel()
      return 413
    }
    chunks.push(value)
  }
  if (length !== null && size !== Number(length)) return null
  const raw = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(
    Buffer.concat(chunks, size),
  )
  return decode(raw)
}

// An erased workspace must stay missing to both owners and approval links.
// Keep the conditional-write version so a stale mutation cannot restore it.
async function existing(id: string) {
  const record = await readRegister<Register | { erased: true }>(id)
  if (!record || 'erased' in record.data) return null
  return { data: record.data, version: record.version }
}

// A reservation competes with other buyers, a newer export, a revocation or
// erasure. After a lost compare-and-swap, re-evaluate the original command
// against a fresh snapshot. Never reuse the previous approval or mutated book.
async function release(
  workspaceId: string,
  command: ReleaseAction,
  snapshot: { data: Register; version: string },
) {
  const deadline = Date.now() + 8000
  for (let attempt = 0; ; attempt++) {
    const { data, version } = snapshot
    const state = releaseInputs(data)
    applyRelease(state, command)
    if (!state.book || Buffer.byteLength(JSON.stringify(state.book)) > maxBook)
      throw new RegisterError('This release ledger is full.', 413)
    const replay = state.book === data.book
    data.book = state.book
    const response = reply({ workspaceId, workspace: viewRegister(data) })
    if (replay) return response
    try {
      await writeRegister(workspaceId, data, version)
      return response
    } catch (error) {
      // A timeout may indicate a committed write. Only a proven version
      // conflict permits an automatic retry. The request ID stays unchanged.
      if (!(error instanceof RegisterConflict) || attempt >= 7 || Date.now() >= deadline)
        throw error
    }
    await new Promise((resolve) =>
      setTimeout(resolve, 10 + Math.random() * Math.min(250, 20 * 2 ** attempt)),
    )
    const fresh = await existing(workspaceId)
    if (!fresh) return loginRequired()
    snapshot = fresh
  }
}

async function handle(body: Action, request: Request) {
  const expected = request.headers.get('x-santashield-workspace')
  if (body.action === 'logout') {
    if (expected !== null && expected !== (await currentRegisterId())) return loginRequired()
    return setRegisterCookie(reply({}), null)
  }
  if (!registerReady()) return unavailable()
  if (body.action === 'create') {
    const data = newRegister(body.name)
    if (!(await reserveWorkspace(request)))
      return fail(429, 'The workspace creation limit has been reached. Try again tomorrow.')
    const { code, id } = newAccess()
    await writeRegister(id, data, null)
    return setRegisterCookie(reply({ workspaceId: id, workspace: viewRegister(data), code }), code)
  }

  if (body.action === 'preview' || body.action === 'decide') {
    const { workspaceId, id, token } = body
    if (!guestAddress(workspaceId, id, token)) return guestUnavailable()
    const record = await existing(workspaceId)
    if (!record) return guestUnavailable()
    if (body.action === 'preview') return reply({ approval: viewApproval(record.data, id, token) })
    if ((await currentRegisterId()) === workspaceId) {
      viewApproval(record.data, id, token)
      return fail(
        403,
        'This browser is signed in to the issuing workspace. Ask your reviewer to open the link on their own device.',
      )
    }
    decide(record.data, id, token, body.decision)
    await writeRegister(workspaceId, record.data, record.version)
    return reply({})
  }

  const workspaceId = body.action === 'login' ? registerId(body.code) : await currentRegisterId()
  if (!workspaceId) return loginRequired()
  // A new sign-in in another tab replaces this origin's shared browser cookie.
  // The tab initiating a write must still be displaying that same workspace.
  if (body.action !== 'login' && body.action !== 'load' && expected !== workspaceId)
    return loginRequired()
  if (body.action === 'erase' && !(await confirmsCurrentAccess(body.code)))
    return fail(403, 'Enter the access code for the current workspace to confirm deletion.')
  const record = await existing(workspaceId)
  if (!record) return loginRequired()
  const { data, version } = record
  if (body.action === 'erase') {
    await writeRegister(workspaceId, { erased: true }, version)
    return setRegisterCookie(reply({}), null)
  }
  if (body.action === 'login')
    return setRegisterCookie(reply({ workspaceId, workspace: viewRegister(data) }), body.code)
  if (body.action === 'load') return reply({ workspaceId, workspace: viewRegister(data) })
  let guest: Reply['guest']
  switch (body.action) {
    case 'audit':
      return reply({ audit: signRelease(auditPayload(releaseInputs(data), workspaceId)) })
    case 'setLimit':
    case 'reserve':
    case 'dispatch':
    case 'cancel':
    case 'settle':
      return release(workspaceId, body, record)
    case 'add': {
      const { campaign, token } = addCampaign(data, body.plan)
      guest = { workspaceId, id: campaign.id, token }
      break
    }
    case 'reissue':
      guest = { workspaceId, id: body.id, token: reissue(data, body.id) }
      break
    case 'revoke':
      revoke(data, body.id)
      break
    case 'compare': {
      if (Buffer.byteLength(body.csv, 'utf8') > csvLimit)
        return fail(413, 'Choose a CSV no larger than 512 KiB.')
      const rows = parseBudgets(body.csv, { accountId: body.accountId, currency: body.currency })
      if (rows.length > 200) return fail(422, 'Compare up to 200 campaign rows at a time.')
      const digest = createHash('sha256').update(body.csv, 'utf8').digest('hex')
      reconcile(data, rows, digest)
      break
    }
    default:
      return invalid()
  }
  const response = reply({ workspaceId, workspace: viewRegister(data), guest })
  await writeRegister(workspaceId, data, version)
  return response
}

export async function POST(request: Request) {
  if (process.env.SANTA_HOSTED !== '1') return fail(404, 'Workspaces are unavailable in this mode.')
  if (!validOrigin(request)) return fail(403, 'Use the SantaShield workspace page.')
  const body = await readAction(request).catch(() => null)
  if (body === 413) return fail(413, 'Request too large. Use a CSV no larger than 512 KiB.')
  if (!body) return invalid()
  try {
    return await handle(body, request)
  } catch (error) {
    if (error instanceof RegisterConflict)
      return fail(409, 'Another change was saved first. Refresh the workspace and try again.')
    if (error instanceof BudgetImportError) return fail(422, error.message)
    if (error instanceof RegisterError || error instanceof ReleaseError)
      return fail(error.status, error.message)
    return unavailable()
  }
}
