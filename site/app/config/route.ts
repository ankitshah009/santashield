import { resource } from '../../lib/bridge'
import { hostedConfig } from '../../lib/hosted'
export const dynamic = 'force-dynamic'
export function GET() {
  if (process.env.SANTA_HOSTED === '1') return hostedConfig()
  return resource('/config')
}
