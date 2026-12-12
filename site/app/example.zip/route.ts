import { fixture } from '../../lib/assets'
import { resource } from '../../lib/bridge'
export const dynamic = 'force-dynamic'
export async function GET() {
  if (process.env.SANTA_HOSTED !== '1') return resource('/example.zip')
  const headers = { 'Cache-Control': 'private, no-store' }
  return new Response(new Uint8Array(await fixture('example.zip')), {
    headers: {
      ...headers,
      'Content-Type': 'application/zip',
      'Content-Disposition': 'attachment; filename="evergreen-sample.zip"',
    },
  })
}
