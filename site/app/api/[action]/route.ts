import { submit } from '../../../lib/bridge'
export async function POST(request: Request, context: { params: Promise<{ action: string }> }) {
  return submit(request, (await context.params).action)
}
