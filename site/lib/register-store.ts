import 'server-only'
import { BlobPreconditionFailedError, get, put } from '@vercel/blob'
import { createCipheriv, createDecipheriv, createHash, hkdfSync, randomBytes } from 'node:crypto'
import { constants } from 'node:fs'
import { lstat, mkdir, open, rename, unlink } from 'node:fs/promises'
import { isAbsolute } from 'node:path'

// The register contains campaign records. No names, paths or contents go into diagnostics.
const domain = 'santashield/register/v1'
const maxBytes = 4 * 1024 * 1024
const nonceBytes = 12
const tagBytes = 16
const maxEnvelope = maxBytes + nonceBytes + tagBytes
const unavailable = () => new Error('Private register unavailable.')
const hash = (data: string | Buffer) => createHash('sha256').update(data).digest('hex')
const requestTimeout = () => AbortSignal.timeout(12_000)

export class RegisterConflict extends Error {
  constructor() {
    super('The workspace changed. Refresh and try again.')
    this.name = 'RegisterConflict'
  }
}

// This reports configuration, not a successful connection. The SDK can obtain OIDC
// credentials from the request context on Vercel without a long-lived token.
export function registerReady(): boolean {
  const env = process.env
  if (!env.SANTA_SESSION_SECRET || env.SANTA_SESSION_SECRET.trim().length < 32) return false
  if (env.SANTA_REGISTER_DIR !== undefined) {
    return (
      env.VERCEL === undefined &&
      isAbsolute(env.SANTA_REGISTER_DIR) &&
      env.SANTA_REGISTER_DIR !== '/'
    )
  }
  return Boolean(
    env.BLOB_READ_WRITE_TOKEN?.trim() ||
    (env.BLOB_STORE_ID?.trim() && (env.VERCEL === '1' || env.VERCEL_OIDC_TOKEN?.trim())),
  )
}

function workspace(id: string) {
  if (!registerReady() || typeof id !== 'string' || !/^[a-f0-9]{64}$/.test(id)) throw unavailable()
  // Object locations stay stable after a configuration error. A wrong master key must
  // cause authentication failure instead of silently initializing an empty register.
  const name = hash(domain + '/' + id)
  const key = Buffer.from(
    hkdfSync('sha256', process.env.SANTA_SESSION_SECRET!, Buffer.from(id, 'hex'), domain, 32),
  )
  const pathname = domain + '/' + name + '.bin'
  return { pathname, key, dir: process.env.SANTA_REGISTER_DIR, name }
}
type Workspace = ReturnType<typeof workspace>
type Stored = { bytes: Buffer; version: string }

function encode<T>({ key, pathname }: Workspace, data: T): Buffer {
  const message = Buffer.from(
    JSON.stringify(data, (_, value) => {
      if (typeof value === 'number' && !Number.isFinite(value)) throw unavailable()
      return value
    }),
    'utf8',
  )
  if (message.length > maxBytes) throw unavailable()
  const nonce = randomBytes(nonceBytes)
  const cipher = createCipheriv('aes-256-gcm', key, nonce)
  cipher.setAAD(Buffer.from(pathname))
  return Buffer.concat([nonce, cipher.update(message), cipher.final(), cipher.getAuthTag()])
}

function decode<T>({ key, pathname }: Workspace, bytes: Buffer): T {
  if (bytes.length <= nonceBytes + tagBytes || bytes.length > maxEnvelope) throw unavailable()
  const cipher = createDecipheriv('aes-256-gcm', key, bytes.subarray(0, nonceBytes))
  cipher.setAAD(Buffer.from(pathname))
  cipher.setAuthTag(bytes.subarray(-tagBytes))
  const plain = Buffer.concat([
    cipher.update(bytes.subarray(nonceBytes, -tagBytes)),
    cipher.final(),
  ])
  return JSON.parse(plain.toString('utf8')) as T
}

// Never let an empty tag, wildcard, list or weak validator turn a compare-and-swap
// into an unconditional upload. Keep the exact quotes returned by the Blob SDK.
function strongTag(value: string) {
  return (
    typeof value === 'string' &&
    /^(?:"[a-zA-Z0-9._+/=:-]{1,256}"|[a-zA-Z0-9._+=:-]{1,256})$/.test(value)
  )
}

async function readBlob(pathname: string): Promise<Stored | null> {
  const result = await get(pathname, {
    access: 'private',
    useCache: false,
    // Compression can replace the stored ETag with a weak validator as the
    // workspace grows. Read the original bytes for the next conditional write.
    headers: { 'accept-encoding': 'identity' },
    abortSignal: requestTimeout(),
  })
  if (result === null) return null
  if (result.statusCode !== 200) throw unavailable()
  const { etag, size } = result.blob
  if (result.blob.pathname !== pathname || !strongTag(etag) || size > maxEnvelope) {
    await result.stream.cancel()
    throw unavailable()
  }
  // The SDK reports zero when the origin omits Content-Length. Bound the actual stream.
  const chunks: Buffer[] = []
  let total = 0
  const reader = result.stream.getReader()
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      total += value.byteLength
      if (total > maxEnvelope) {
        await reader.cancel()
        throw unavailable()
      }
      chunks.push(Buffer.from(value))
    }
  } finally {
    reader.releaseLock()
  }
  if (size && total !== size) throw unavailable()
  return { bytes: Buffer.concat(chunks, total), version: etag }
}

async function writeBlob(record: Workspace, bytes: Buffer, prior: string | null) {
  const { pathname } = record
  try {
    const result = await put(pathname, bytes, {
      access: 'private',
      addRandomSuffix: false,
      contentType: 'application/octet-stream',
      abortSignal: requestTimeout(),
      ...(prior === null ? { allowOverwrite: false } : { allowOverwrite: true, ifMatch: prior }),
    })
    if (result.pathname !== pathname || !strongTag(result.etag)) throw unavailable()
  } catch (error) {
    if (error instanceof BlobPreconditionFailedError) throw new RegisterConflict()
    // Duplicate creates can surface as a generic SDK error. Only classify an existing
    // authenticated record as a collision, never retry with overwrite enabled.
    if (prior === null) {
      const existing = await readBlob(pathname)
      if (existing) {
        decode(record, existing.bytes)
        throw new RegisterConflict()
      }
    }
    throw unavailable()
  }
}

// Explicit test directory only. Atomic rename keeps readers out of partial writes.
async function readFileRecord(path: string): Promise<Stored | null> {
  try {
    const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW)
    try {
      const stat = await file.stat()
      if (!stat.isFile() || stat.size > maxEnvelope) throw unavailable()
      const bytes = await file.readFile()
      return { bytes, version: hash(bytes) }
    } finally {
      await file.close()
    }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw error
  }
}

async function writeFileRecord(dir: string, name: string, bytes: Buffer, prior: string | null) {
  await mkdir(dir, { recursive: true, mode: 0o700 })
  if (!(await lstat(dir)).isDirectory()) throw unavailable()
  const path = dir + '/' + name + '.bin'
  const lock = path + '.writing'
  const file = await open(lock, 'wx', 0o600).catch((error: NodeJS.ErrnoException) => {
    if (error.code === 'EEXIST') throw new RegisterConflict()
    throw error
  })
  let published = false
  try {
    const current = await readFileRecord(path)
    if ((current?.version ?? null) !== prior) throw new RegisterConflict()
    await file.writeFile(bytes)
    await file.sync()
    await rename(lock, path)
    published = true
  } finally {
    await file.close()
    if (!published) await unlink(lock)
  }
}

export async function readRegister<T>(id: string): Promise<{ data: T; version: string } | null> {
  try {
    const record = workspace(id)
    const stored = record.dir
      ? await readFileRecord(record.dir + '/' + record.name + '.bin')
      : await readBlob(record.pathname)
    if (!stored) return null
    return { data: decode<T>(record, stored.bytes), version: stored.version }
  } catch {
    throw unavailable()
  }
}

export async function writeRegister<T>(
  id: string,
  data: T,
  priorVersion: string | null,
): Promise<void> {
  try {
    if (priorVersion !== null && !strongTag(priorVersion)) throw unavailable()
    const record = workspace(id)
    const bytes = encode(record, data)
    if (record.dir) return await writeFileRecord(record.dir, record.name, bytes, priorVersion)
    await writeBlob(record, bytes, priorVersion)
  } catch (error) {
    if (error instanceof RegisterConflict) throw error
    throw unavailable()
  }
}
