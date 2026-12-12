import { fixture } from '../../lib/assets'
import { resource } from '../../lib/bridge'
export const dynamic = 'force-dynamic'
export async function GET() {
  if (process.env.SANTA_HOSTED !== '1') return resource('/creative')
  return new Response(new Uint8Array(await fixture('creative.png')), {
    headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=3600' },
  })
}
