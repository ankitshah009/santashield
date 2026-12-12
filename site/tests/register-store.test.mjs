import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { readFile, readdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { availableParallelism, tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, it } from 'node:test'
import ts from 'typescript'
import { BlobPreconditionFailedError } from '@vercel/blob'

// Isolate environment and SDK per case. A forgotten mock must never contact an actual store.
const source = await readFile(new URL('../lib/register-store.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const nodeRequire = createRequire(import.meta.url)
const secret = () => randomBytes(32).toString('hex')
const id = secret()
const alternate = secret()
const data = { campaign: 'Holiday collection', cents: 500000, items: ['冬', 'a', '🎄'] }
const unavailable = /^Error: Private register unavailable\.$/

function store(env, sdk = {}) {
  const exports = {}
  const load = (name) => {
    if (name === 'server-only') return {}
    if (name === '@vercel/blob') return { BlobPreconditionFailedError, ...sdk }
    assert.ok(name.startsWith('node:'))
    return nodeRequire(name)
  }
  new Function('require', 'process', 'exports', compiled)(load, { env }, exports)
  return exports
}

async function temporary(t) {
  const dir = await mkdtemp(join(tmpdir(), 'santa-register-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const env = { SANTA_SESSION_SECRET: secret(), SANTA_REGISTER_DIR: dir }
  return { dir, env, ...store(env) }
}

function cloud(sdk) {
  return store({ VERCEL: '1', BLOB_STORE_ID: 'test', SANTA_SESSION_SECRET: secret() }, sdk)
}

function result(pathname, bytes, etag = '"version-1"') {
  return {
    statusCode: 200,
    blob: { pathname, size: bytes.length, etag },
    stream: new ReadableStream({
      start(c) {
        c.enqueue(bytes.subarray(0, 16))
        c.enqueue(bytes.subarray(16))
        c.close()
      },
    }),
  }
}

describe('private workspace register', { concurrency: availableParallelism() }, () => {
  it('requires a storage backend and refuses the test directory on Vercel', async () => {
    const key = { SANTA_SESSION_SECRET: secret() }
    for (const env of [
      {},
      key,
      { ...key, SANTA_REGISTER_DIR: 'relative' },
      { ...key, SANTA_REGISTER_DIR: tmpdir(), VERCEL: '1', BLOB_READ_WRITE_TOKEN: 'ignored' },
      { ...key, BLOB_STORE_ID: 'missing-oidc' },
      { SANTA_SESSION_SECRET: 'short', BLOB_READ_WRITE_TOKEN: 'test' },
    ]) {
      const api = store(env)
      assert.equal(api.registerReady(), false)
      await assert.rejects(api.readRegister(id), unavailable)
      await assert.rejects(api.writeRegister(id, data, null), unavailable)
    }
    assert.equal(cloud().registerReady(), true)
    assert.equal(store({ ...key, BLOB_READ_WRITE_TOKEN: 'test' }).registerReady(), true)
  })

  it('persists encrypted records across independent instances without retaining identifiers', async (t) => {
    const api = await temporary(t)
    assert.equal(await api.readRegister(id), null)
    await api.writeRegister(id, data, null)
    const other = store(api.env)
    const saved = await other.readRegister(id)
    assert.deepEqual(saved.data, data)
    const files = await readdir(api.dir)
    assert.equal(files.length, 1)
    assert.ok(!files[0].includes(id))
    const raw = await readFile(join(api.dir, files[0]))
    assert.ok(!raw.includes(data.campaign) && !raw.includes(id))
    await other.writeRegister(id, data, saved.version)
    assert.notEqual((await api.readRegister(id)).version, saved.version)
    await assert.rejects(api.writeRegister(id, data, saved.version), api.RegisterConflict)
  })

  it('commits one simultaneous create and one simultaneous update from the same version', async (t) => {
    const api = await temporary(t)
    const racers = Array.from({ length: Math.max(8, availableParallelism()) }, (_, i) => i)
    for (const round of [1, 2]) {
      const prior = (await api.readRegister(id))?.version ?? null
      const attempts = await Promise.allSettled(
        racers.map((i) => api.writeRegister(id, { round, i }, prior)),
      )
      const won = attempts.flatMap((v, i) => (v.status === 'fulfilled' ? [i] : []))
      assert.equal(won.length, 1)
      for (const attempt of attempts) {
        if (attempt.status === 'rejected') assert.ok(attempt.reason instanceof api.RegisterConflict)
      }
      assert.deepEqual((await api.readRegister(id)).data, { round, i: won[0] })
    }
  })

  it('rejects changed tags, wrong secrets and ciphertext moved between workspaces', async (t) => {
    const api = await temporary(t)
    await api.writeRegister(id, data, null)
    const [first] = await readdir(api.dir)
    const file = join(api.dir, first)
    const encoded = await readFile(file)
    await api.writeRegister(alternate, { owner: 'different' }, null)
    const second = (await readdir(api.dir)).find((name) => name !== first)
    await writeFile(join(api.dir, second), encoded)
    await assert.rejects(api.readRegister(alternate), unavailable)
    const wrong = store({ ...api.env, SANTA_SESSION_SECRET: secret() })
    await assert.rejects(wrong.readRegister(id), unavailable)
    encoded[encoded.length - 1] ^= 1
    await writeFile(file, encoded)
    await assert.rejects(api.readRegister(id), unavailable)
    await assert.rejects(api.writeRegister(id, data, null), api.RegisterConflict)
  })

  it('rejects invalid identifiers, missing tags, wildcards, unsafe values and oversize input before upload', async () => {
    let calls = 0
    const api = cloud({
      get() {
        calls++
      },
      put() {
        calls++
      },
    })
    for (const bad of [undefined, '../', 'A'.repeat(64), '0'.repeat(63), id + '.bin', [id]]) {
      await assert.rejects(api.readRegister(bad), unavailable)
      await assert.rejects(api.writeRegister(bad, data, null), unavailable)
    }
    for (const tag of [undefined, '*', '', 'W/"abc"', '"a","b"', 'foo\nbar', false]) {
      await assert.rejects(api.writeRegister(id, data, tag), unavailable)
    }
    for (const value of [undefined, Infinity, 1n, 'a'.repeat(4 * 1024 * 1024)]) {
      await assert.rejects(api.writeRegister(id, value, null), unavailable)
    }
    assert.equal(calls, 0)
  })

  it('sends private create-only writes, uncached reads and exact conditional ETags', async () => {
    const uploads = []
    const reads = []
    const api = cloud({
      async put(pathname, bytes, options) {
        uploads.push({ pathname, bytes, options })
        if (uploads.length === 3) throw new BlobPreconditionFailedError()
        return { pathname, etag: '"version-' + uploads.length + '"' }
      },
      async get(pathname, options) {
        reads.push({ pathname, options })
        return uploads.length ? result(pathname, uploads[0].bytes) : null
      },
    })
    assert.equal(await api.readRegister(id), null)
    await api.writeRegister(id, data, null)
    const saved = await api.readRegister(id)
    assert.deepEqual(saved, { data, version: '"version-1"' })
    await api.writeRegister(id, { cents: 1 }, saved.version)
    await assert.rejects(api.writeRegister(id, data, saved.version), api.RegisterConflict)
    assert.equal(uploads.length, 3)
    for (const [index, upload] of uploads.entries()) {
      assert.equal(upload.options.access, 'private')
      assert.equal(upload.options.addRandomSuffix, false)
      assert.equal(upload.options.allowOverwrite, index !== 0)
      assert.equal(upload.options.ifMatch, index === 0 ? undefined : saved.version)
      assert.ok(!upload.pathname.includes(id) && !upload.bytes.includes(data.campaign))
    }
    for (const read of reads) {
      assert.equal(read.options.useCache, false)
      assert.equal(read.options.access, 'private')
      assert.equal(read.options.headers['accept-encoding'], 'identity')
      assert.equal(read.pathname, uploads[0].pathname)
    }
  })

  it('retains the strong version when a comparison grows beyond the compression threshold', async () => {
    let encrypted
    let tag
    let generation = 0
    const api = cloud({
      async put(pathname, bytes, options) {
        assert.equal(options.ifMatch, tag)
        encrypted = bytes
        tag = '"v' + ++generation + '"'
        return { pathname, etag: tag }
      },
      async get(pathname, options) {
        const compressed =
          encrypted.length > 1024 && options.headers?.['accept-encoding'] !== 'identity'
        return result(pathname, encrypted, compressed ? 'W/' + tag : tag)
      },
    })
    const checks = Array.from({ length: 6 }, () => ({ ...data, digest: secret() }))
    await api.writeRegister(id, data, null)
    for (const report of [checks, [...checks, ...checks], []]) {
      const current = await api.readRegister(id)
      await api.writeRegister(id, { ...data, report }, current.version)
      if (report.length > 6) assert.ok(encrypted.length > 1024)
      assert.deepEqual((await api.readRegister(id)).data.report, report)
    }
  })

  it('recognizes a duplicate create only with authenticated evidence of an existing row', async () => {
    let existing
    const api = cloud({
      async put(pathname, bytes) {
        if (existing) throw new Error('provider message')
        existing = bytes
        return { pathname, etag: '"v1"' }
      },
      async get(pathname) {
        return result(pathname, existing)
      },
    })
    await api.writeRegister(id, data, null)
    await assert.rejects(api.writeRegister(id, { duplicate: true }, null), api.RegisterConflict)
    await assert.rejects(api.writeRegister(alternate, data, null), unavailable)
  })

  it('surfaces no provider details and treats missing ETags, truncation and outages as errors', async () => {
    const fail = () => {
      throw new Error('sensitive provider detail')
    }
    for (const get of [
      fail,
      () => ({ statusCode: 304 }),
      (pathname) => result(pathname, Buffer.alloc(59), ''),
      (pathname) => result(pathname, Buffer.alloc(10)),
      (pathname) => result(pathname, Buffer.alloc(4 * 1024 * 1024 + 29)),
    ]) {
      const api = cloud({ get, put: fail })
      await assert.rejects(api.readRegister(id), unavailable)
      await assert.rejects(api.writeRegister(id, data, null), unavailable)
      await assert.rejects(api.writeRegister(id, data, '"v1"'), unavailable)
    }
  })
})
