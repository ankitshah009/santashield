import { releasePublicKey } from '../../../lib/release-proof'

export const dynamic = 'force-dynamic'

export function GET() {
  const headers = { 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff' }
  if (process.env.SANTA_HOSTED !== '1') return new Response(null, { status: 404, headers })
  try {
    return Response.json({ public_key: releasePublicKey() }, { headers })
  } catch {
    return new Response(null, { status: 503, headers })
  }
}
