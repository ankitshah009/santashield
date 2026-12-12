import { authBody, authResponse, endSession } from '../../../lib/auth'

export async function POST(request: Request) {
  const body = await authBody(request)
  if (!body || Object.keys(body).length) return authResponse(403)
  return endSession()
}
