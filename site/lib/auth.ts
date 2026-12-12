import 'server-only'

import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto'
import { cookies, headers } from 'next/headers'
import { NextResponse } from 'next/server'

export type Role = 'reviewer' | 'operator'
export type Session = { role: Role; id: string; expires: number }

const cookieName = '__Host-santa-review'
const lifetime = 3600
const options = { path: '/', secure: true, httpOnly: true, sameSite: 'strict' } as const
const now = () => Math.floor(Date.now() / 1000)

function sessionKey() {
  const secret = process.env.SANTA_SESSION_SECRET
  return process.env.SANTA_HOSTED === '1' && secret && secret.length >= 32 ? secret : null
}

function operatorHash() {
  const digest = process.env.SANTA_OPERATOR_HASH ?? ''
  return /^[a-f0-9]{64}$/.test(digest) ? digest : null
}

export function operatorEnabled() {
  return !!sessionKey() && !!operatorHash()
}

function provider() {
  const secret = sessionKey()
  const client = process.env.WORKOS_CLIENT_ID
  const key = process.env.WORKOS_API_KEY
  const redirect = process.env.WORKOS_REDIRECT_URI
  if (!secret || !client || !key || !redirect || !URL.canParse(redirect)) return null
  const url = new URL(redirect)
  if (url.protocol !== 'https:' || url.origin + '/auth/callback' !== redirect) return null
  const allowed = (process.env.SANTA_OPERATOR_EMAILS ?? '')
    .split(',')
    .map((value) => value.trim().toLowerCase())
    .filter(Boolean)
  return { secret, client, key, redirect, host: url.host, allowed }
}

export async function workosEnabled() {
  const config = provider()
  return !!config && config.host === (await headers()).get('host')
}

function roleScope(role: Role) {
  if (role === 'reviewer') return 'sample'
  const config = provider()
  return JSON.stringify([operatorHash(), config?.client, config?.allowed])
}

// Bind each cookie to its deployment host. Rotating the invitation also invalidates
// operator sessions, without interrupting anyone trying the sample campaign.
function sign(secret: string, host: string, data: string, scope: string) {
  return createHmac('sha256', secret)
    .update(JSON.stringify(['santashield-login-v1', host, scope, data]))
    .digest('hex')
}

export async function session(): Promise<Session | null> {
  const secret = sessionKey()
  if (!secret) return null
  const value = (await cookies()).get(cookieName)?.value
  if (!value || value.length > 130) return null
  const match = /^(reviewer|operator)\.([a-f0-9]{32})\.(\d{10})\.([a-f0-9]{64})$/.exec(value)
  if (!match) return null
  const [, role, id, exp, signature] = match
  if (role !== 'operator' && role !== 'reviewer') return null
  const expires = Number(exp)
  const time = now()
  if (expires <= time || expires > time + lifetime) return null
  const host = (await headers()).get('host')
  const scope = roleScope(role)
  if (!host) return null
  const expected = sign(secret, host, [role, id, exp].join('.'), scope)
  if (!timingSafeEqual(Buffer.from(signature), Buffer.from(expected))) return null
  return { role, id, expires }
}

export function authResponse(status: number) {
  return NextResponse.json(
    { ok: status === 200 },
    {
      status,
      headers: { 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff' },
    },
  )
}

export async function authBody(request: Request): Promise<Record<string, unknown> | null> {
  if (process.env.SANTA_HOSTED !== '1' || new URL(request.url).search) return null
  const headers = request.headers
  const host = headers.get('host')
  if (!host) return null
  const loopback = /^(?:127\.0\.0\.1|localhost)(?::\d{1,5})?$/.test(host)
  const origin = headers.get('origin')
  const site = headers.get('sec-fetch-site')
  if (
    (origin !== 'https://' + host && !(loopback && origin === 'http://' + host)) ||
    (site && site !== 'same-origin') ||
    headers.get('x-santashield') !== 'login' ||
    headers.get('content-type')?.split(';')[0] !== 'application/json'
  )
    return null
  const length = headers.get('content-length') ?? ''
  if (!/^\d{1,4}$/.test(length) || Number(length) < 2 || Number(length) > 1024) return null
  try {
    const bytes = await request.arrayBuffer()
    if (bytes.byteLength !== Number(length)) return null
    const body: unknown = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
    return body && typeof body === 'object' && !Array.isArray(body)
      ? (body as Record<string, unknown>)
      : null
  } catch {
    return null
  }
}

export async function startSession(host: string, body: Record<string, unknown>) {
  const secret = sessionKey()
  if (!secret) return authResponse(503)
  const { role, code } = body
  if (role === 'operator') {
    const digest = operatorHash()
    if (
      !digest ||
      Object.keys(body).length !== 2 ||
      typeof code !== 'string' ||
      code.length < 32 ||
      code.length > 256
    )
      return authResponse(401)
    const submitted = createHash('sha256').update(code).digest()
    if (!timingSafeEqual(submitted, Buffer.from(digest, 'hex'))) return authResponse(401)
  } else if (role !== 'reviewer' || Object.keys(body).length !== 1) {
    return authResponse(400)
  } else if (await session()) {
    // Another tab may have signed in since the public page was rendered.
    // Never replace that session or downgrade an operator to a reviewer.
    return authResponse(200)
  }
  return issue(authResponse(200), host, secret, role)
}

function issue(response: NextResponse, host: string, secret: string, role: Role) {
  const data = [role, randomBytes(16).toString('hex'), now() + lifetime].join('.')
  response.cookies.set(cookieName, data + '.' + sign(secret, host, data, roleScope(role)), {
    ...options,
    maxAge: lifetime,
  })
  return response
}

export function endSession() {
  const response = authResponse(200)
  response.cookies.set(cookieName, '', { ...options, maxAge: 0 })
  response.cookies.set(stateName, '', { ...stateOptions, maxAge: 0 })
  return response
}

// Only the five-minute OAuth handshake cookie travels on the return navigation.
// The review cookie remains Strict and never holds identity or provider tokens.
const stateName = '__Host-santa-auth'
const stateOptions = { ...options, sameSite: 'lax', maxAge: 300 } as const
const privateHeaders = { 'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer' }

export function workosStart(request: Request) {
  const config = provider()
  if (!config || config.host !== request.headers.get('host')) return authResponse(404)
  if (new URL(request.url).search || request.headers.get('sec-fetch-site') === 'cross-site')
    return authResponse(403)
  const state = randomBytes(32).toString('hex')
  const expires = now() + stateOptions.maxAge
  const proof = sign(config.secret, config.host, state + '.' + expires, 'workos-v1')
  const url = new URL('https://api.workos.com/user_management/authorize')
  url.search = new URLSearchParams({
    client_id: config.client,
    redirect_uri: config.redirect,
    response_type: 'code',
    provider: 'authkit',
    state,
  }).toString()
  const response = NextResponse.redirect(url, { status: 303, headers: privateHeaders })
  response.cookies.set(stateName, expires + '.' + proof, stateOptions)
  return response
}

export async function workosCallback(request: Request) {
  const config = provider()
  if (!config || config.host !== request.headers.get('host')) return authResponse(404)
  const fail = () => {
    const response = NextResponse.redirect(new URL('/login?workos=failed', config.redirect), {
      status: 303,
      headers: privateHeaders,
    })
    response.cookies.set(stateName, '', { ...stateOptions, maxAge: 0 })
    return response
  }
  const params = new URL(request.url).searchParams
  const state = params.get('state')
  const code = params.get('code')
  const raw = (await cookies()).get(stateName)?.value ?? ''
  const match = /^(\d{10})\.([a-f0-9]{64})$/.exec(raw)
  if (
    !match ||
    !state ||
    !/^[a-f0-9]{64}$/.test(state) ||
    !code ||
    code.length > 2048 ||
    params.has('error') ||
    params.getAll('state').length !== 1 ||
    params.getAll('code').length !== 1
  )
    return fail()
  const [, expires, proof] = match
  const time = now()
  if (Number(expires) <= time || Number(expires) > time + stateOptions.maxAge) return fail()
  const expected = sign(config.secret, config.host, state + '.' + expires, 'workos-v1')
  if (!timingSafeEqual(Buffer.from(proof), Buffer.from(expected))) return fail()
  try {
    const exchange = await fetch('https://api.workos.com/user_management/authenticate', {
      method: 'POST',
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(10000),
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        client_id: config.client,
        client_secret: config.key,
        grant_type: 'authorization_code',
        code,
      }),
    })
    if (!exchange.ok) return fail()
    const result = await exchange.json()
    const user = result?.user
    if (
      !user ||
      typeof user.id !== 'string' ||
      !user.id ||
      result.impersonator ||
      result.authentication_method === 'Impersonation' ||
      typeof user.email !== 'string'
    )
      return fail()
    const operator =
      user.email_verified === true && config.allowed.includes(user.email.trim().toLowerCase())
    const destination = operator ? '/operator' : '/review'
    // Finish the cross-site navigation before the browser sends a Strict cookie.
    const response = new NextResponse(
      '<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><meta http-equiv="refresh" content="0;url=' +
        destination +
        '"><title>SantaShield</title><a href="' +
        destination +
        '">Continue to SantaShield</a>',
      { headers: { ...privateHeaders, 'Content-Type': 'text/html; charset=utf-8' } },
    )
    response.cookies.set(stateName, '', { ...stateOptions, maxAge: 0 })
    return issue(response, config.host, config.secret, operator ? 'operator' : 'reviewer')
  } catch {
    return fail()
  }
}
