import { workosStart } from '../../../lib/auth'

export const dynamic = 'force-dynamic'

export function GET(request: Request) {
  return workosStart(request)
}
