import 'server-only'

import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto'
import { isIP } from 'node:net'
import { cookies } from 'next/headers'
import type { NextResponse } from 'next/server'
import { readRegister, RegisterConflict, writeRegister } from './register-store'

const cookie = '__Host-santa-workspace'
const days = 30
const perAddress = 12
const globalLimit = 500
const hash = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex')
const limiterId = hash('SantaShield workspace creation quota v1')

export function registerId(code: unknown): string | null {
  return typeof code === 'string' && /^[a-f0-9]{64}$/.test(code) ? hash(code) : null
}

export async function currentRegisterId() {
  return registerId((await cookies()).get(cookie)?.value)
}

export async function confirmsCurrentAccess(code: string) {
  const active = (await cookies()).get(cookie)?.value
  return (
    !!active &&
    !!registerId(active) &&
    !!registerId(code) &&
    timingSafeEqual(Buffer.from(active), Buffer.from(code))
  )
}

export function setRegisterCookie(response: NextResponse, code: string | null) {
  response.cookies.set(cookie, code ?? '', {
    secure: true,
    httpOnly: true,
    sameSite: 'strict',
    path: '/',
    maxAge: code ? days * 86400 : 0,
  })
  return response
}

export function newAccess() {
  const code = randomBytes(32).toString('hex')
  return { code, id: hash(code) }
}

export function guestAddress(workspaceId: unknown, id: unknown, token: unknown) {
  return (
    typeof workspaceId === 'string' &&
    /^[a-f0-9]{64}$/.test(workspaceId) &&
    workspaceId !== limiterId &&
    typeof id === 'string' &&
    /^[a-f0-9]{32}$/.test(id) &&
    typeof token === 'string' &&
    /^[A-Za-z0-9_-]{43}$/.test(token)
  )
}

type Quota = { day: string; total: number; clients: Record<string, number> }

function address(request: Request) {
  // Only the platform may vouch for a forwarded address. A local test process
  // shares a single bucket regardless of client-supplied forwarding headers.
  if (process.env.VERCEL !== '1') {
    if (
      process.env.SANTA_REGISTER_DIR &&
      /^(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/.test(request.headers.get('host') ?? '')
    ) {
      return '127.0.0.1'
    }
    return null
  }
  const ip = request.headers.get('x-vercel-forwarded-for') ?? ''
  return isIP(ip) ? ip.toLowerCase() : null
}

// Keep one bounded private object. Only a successful compare-and-swap reserves
// capacity, so concurrent functions cannot each consume the last slot.
export async function reserveWorkspace(request: Request): Promise<boolean> {
  const ip = address(request)
  const secret = process.env.SANTA_SESSION_SECRET
  if (!ip || !secret || secret.length < 32) throw new Error('Quota unavailable.')
  for (let attempt = 0; attempt < 6; attempt++) {
    const record = await readRegister<Quota>(limiterId)
    const day = new Date().toISOString().slice(0, 10)
    if (record && record.data.day > day) throw new Error('Quota unavailable.')
    const client = createHmac('sha256', secret)
      .update('workspace-quota-v1/' + day + '/' + ip)
      .digest('hex')
    const quota: Quota = record?.data.day === day ? record.data : { day, total: 0, clients: {} }
    const used = quota.clients[client] ?? 0
    if (used >= perAddress || quota.total >= globalLimit) return false
    const next: Quota = {
      day,
      total: quota.total + 1,
      clients: { ...quota.clients, [client]: used + 1 },
    }
    try {
      await writeRegister(limiterId, next, record?.version ?? null)
      return true
    } catch (error) {
      if (!(error instanceof RegisterConflict) || attempt === 5) throw error
      await new Promise((resolve) => setTimeout(resolve, (attempt + 1) * 20 + Math.random() * 50))
    }
  }
  throw new Error('Quota unavailable.')
}
