import { NextResponse, type NextRequest } from 'next/server'

export function proxy(request: NextRequest) {
  const host = request.headers.get('host') ?? ''
  const origin = request.headers.get('origin')
  const hosted = process.env.SANTA_HOSTED === '1'
  const loopback = /^(localhost|127\.0\.0\.1)(:\d{1,5})?$/.test(host)
  const site = request.headers.get('sec-fetch-site')
  const expected = (loopback ? 'http://' : 'https://') + host
  // A remote MCP client does not send browser origin headers. Only the public,
  // stateless example tools accept this. Session and workspace APIs never do.
  const remoteTool = hosted && request.nextUrl.pathname === '/mcp' && origin === null && !site
  if (
    (!loopback && (!hosted || !/^[a-z0-9.-]+$/i.test(host))) ||
    (origin && origin !== expected) ||
    (request.method === 'POST' && !remoteTool && (!origin || (site && site !== 'same-origin')))
  ) {
    return new NextResponse(null, { status: 403 })
  }
  const nonce = crypto.randomUUID().replaceAll('-', '')
  const dev = process.env.NODE_ENV === 'development'
  const policy = [
    "default-src 'self'",
    "script-src 'self' 'nonce-" + nonce + "' 'strict-dynamic'" + (dev ? " 'unsafe-eval'" : ''),
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "connect-src 'self'" + (dev ? ' ws:' : ''),
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
  ].join('; ')
  const headers = new Headers(request.headers)
  headers.delete('x-santa-bridge')
  headers.set('Content-Security-Policy', policy)
  const response = NextResponse.next({ request: { headers } })
  response.headers.set('Content-Security-Policy', policy)
  response.headers.set('X-Content-Type-Options', 'nosniff')
  response.headers.set('Referrer-Policy', 'no-referrer')
  response.headers.set('Cross-Origin-Resource-Policy', 'same-origin')
  if (!request.nextUrl.pathname.startsWith('/_next/static/')) {
    response.headers.set('Cache-Control', 'private, no-store')
  }
  response.headers.set('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
  return response
}
