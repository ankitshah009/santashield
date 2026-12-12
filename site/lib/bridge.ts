import 'server-only'
import { hostedAction } from './hosted'

const actions = new Set([
  'start',
  'read',
  'sync',
  'act',
  'proof',
  'suggest',
  'race',
  'seal',
  'connect',
])
const noCache = { 'Cache-Control': 'private, no-store' }
const fail = (status: number, detail: string) =>
  Response.json({ detail }, { status, headers: noCache })

async function forward(path: string, body?: ArrayBuffer) {
  if (process.env.SANTA_HOSTED === '1') return fail(403, 'Private publisher unavailable.')
  const port = Number(process.env.SANTA_API_PORT)
  const token = process.env.SANTA_BRIDGE_TOKEN
  if (!token || !Number.isInteger(port) || port < 1 || port > 65535)
    return fail(503, 'Start the review service with ./preview/run.')
  try {
    const upstream = await fetch('http://127.0.0.1:' + port + path, {
      method: body ? 'POST' : 'GET',
      body,
      redirect: 'error',
      cache: 'no-store',
      headers: {
        'X-Santa-Bridge': token,
        ...(body && { 'X-SantaShield': 'preview', 'Content-Type': 'application/json' }),
      },
      signal: AbortSignal.timeout(32000),
    })
    const headers = new Headers(noCache)
    for (const header of ['content-type', 'content-disposition']) {
      const value = upstream.headers.get(header)
      if (value) headers.set(header, value)
    }
    if (!upstream.ok && !headers.get('content-type')?.startsWith('application/json'))
      return fail(502, 'The review service could not finish this request.')
    return new Response(upstream.body, { status: upstream.status, headers })
  } catch {
    return fail(503, 'Review service unavailable. Check the connection and try again.')
  }
}
export function resource(path: '/config' | '/creative' | '/example.zip') {
  return forward(path)
}

export async function submit(request: Request, action: string) {
  if (!actions.has(action) || new URL(request.url).search) return fail(404, 'Unknown action.')
  const headers = request.headers
  const host = headers.get('host') ?? ''
  const hosted = process.env.SANTA_HOSTED === '1'
  const isLoopback = /^(localhost|127\.0\.0\.1)(:\d{1,5})?$/.test(host)
  const origin = headers.get('origin')
  const site = headers.get('sec-fetch-site')
  const local = isLoopback && origin === 'http://' + host
  const secure = hosted && host.length > 0 && origin === 'https://' + host
  if (
    (!local && !secure) ||
    (site && site !== 'same-origin') ||
    headers.get('x-santashield') !== 'preview' ||
    headers.get('content-type')?.split(';')[0] !== 'application/json'
  )
    return fail(403, 'Use the SantaShield review page.')
  if (hosted) return hostedAction(request, action)
  const length = headers.get('content-length') || ''
  if (!/^[0-9]{1,5}$/.test(length) || Number(length) > 16384 || Number(length) < 2)
    return fail(413, 'Invalid request size.')
  const raw = await request.arrayBuffer()
  if (raw.byteLength !== Number(length)) return fail(400, 'Incomplete request.')
  // Let the verifier parse the exact input once. JSON.parse here would erase duplicate keys.
  return forward('/api/' + action, raw)
}
