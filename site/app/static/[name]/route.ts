import { readFile } from 'node:fs/promises'
import path from 'node:path'
const assets = new Map([
  ['icons.svg', 'image/svg+xml'],
  ['mark.svg', 'image/svg+xml'],
  ['dm-sans.woff2', 'font/woff2'],
])
export async function GET(_: Request, context: { params: Promise<{ name: string }> }) {
  const { name } = await context.params
  const type = assets.get(name)
  if (!type) return new Response(null, { status: 404 })
  // Keep literal directory prefixes so Turbopack only traces the asset directories.
  const bytes =
    process.env.SANTA_HOSTED === '1'
      ? await readFile(path.resolve(process.cwd(), 'static-assets', name))
      : await readFile(path.resolve(process.cwd(), '../santashield/static', name))
  return new Response(new Uint8Array(bytes), {
    headers: { 'Content-Type': type, 'Cache-Control': 'private, max-age=3600' },
  })
}
