import { authBody, authResponse, startSession } from '../../../lib/auth'

export async function POST(request: Request) {
  const body = await authBody(request)
  const host = request.headers.get('host')
  if (!body || !host) return authResponse(403)
  return startSession(host, body)
}
