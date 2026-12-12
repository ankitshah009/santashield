import { handleMcp } from '../../lib/mcp.ts'

export const dynamic = 'force-dynamic'

function endpoint(request: Request) {
  return handleMcp(request, process.env.SANTA_HOSTED === '1')
}

export { endpoint as GET, endpoint as POST }
