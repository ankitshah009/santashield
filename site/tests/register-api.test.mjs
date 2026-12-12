import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { availableParallelism, tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, it } from 'node:test'
import ts from 'typescript'
import * as budgets from '../lib/budget-import.ts'
import * as engine from '../lib/register-engine.ts'

const require = createRequire(import.meta.url)
const hash = (value) => createHash('sha256').update(value).digest('hex')
const random = () => randomBytes(32).toString('hex')
const origin = 'http://127.0.0.1:8146'
const cookie = '__Host-santa-workspace'
const workspaceHeader = 'x-santashield-workspace'
const create = { action: 'create', name: 'Test workspace' }
const load = { action: 'load' }
const plan = {
  accountId: '1234567890',
  campaignId: '9876543210',
  name: 'Holiday collection',
  currency: 'USD',
  basis: 'lifetime',
  cents: 500000,
  client: 'Test client',
  validThrough: '2099-12-31',
}
const add = { action: 'add', plan }
const decision = { result: 'approved', by: 'Test reviewer', note: 'Confirmed' }

async function compile(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const js = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText
  return (env, dependencies = {}) => {
    const exports = {}
    const resolve = (name) => {
      if (name === 'server-only') return {}
      if (Object.hasOwn(dependencies, name)) return dependencies[name]
      assert.ok(name.startsWith('node:') || name === 'next/server', 'Unexpected import ' + name)
      return require(name)
    }
    new Function('require', 'process', 'exports', js)(resolve, { env }, exports)
    return exports
  }
}

const [makeRoute, makeAuth, makeStore] = await Promise.all([
  compile('../app/workspace/api/route.ts'),
  compile('../lib/register-auth.ts'),
  compile('../lib/register-store.ts'),
])

// Every test gets its own encrypted register, mock cookie jar and synthetic server
// credentials. The only storage backend available to this harness is a temp folder.
async function setup(t) {
  const dir = await mkdtemp(join(tmpdir(), 'santa-api-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const env = { SANTA_SESSION_SECRET: random(), SANTA_HOSTED: '1', SANTA_REGISTER_DIR: dir }
  const store = makeStore({ ...env }, { '@vercel/blob': {} })
  const jar = new Map()
  let reads = 0
  const observed = {
    ...store,
    readRegister(id) {
      reads++
      return store.readRegister(id)
    },
  }
  const auth = makeAuth(env, {
    './register-store': observed,
    'next/headers': {
      cookies: async () => ({ get: (key) => (jar.has(key) ? { value: jar.get(key) } : undefined) }),
    },
  })
  const route = makeRoute(env, {
    '../../../lib/register-auth': auth,
    '../../../lib/register-store': observed,
    '../../../lib/register-engine': engine,
    '../../../lib/budget-import': budgets,
  })
  async function send(body, extra = {}, query = '') {
    const headers = {
      host: new URL(origin).host,
      origin,
      'content-type': 'application/json',
      'x-santashield': 'workspace',
      ...extra,
    }
    const request = new Request(origin + '/workspace/api' + query, {
      method: 'POST',
      headers,
      body: typeof body === 'string' ? body : JSON.stringify(body),
    })
    const response = await route.POST(request)
    assert.equal(response.headers.get('cache-control'), 'private, no-store')
    return response
  }
  async function call(body, status = 200, extra = {}, query = '') {
    const response = await send(body, extra, query)
    assert.equal(response.status, status, body.action)
    for (const c of response.cookies.getAll()) {
      assert.equal(c.name, cookie)
      assert.equal(c.secure, true)
      assert.equal(c.httpOnly, true)
      assert.equal(c.path, '/')
      assert.equal(c.sameSite, 'strict')
      if (c.maxAge === 0) jar.delete(c.name)
      else {
        assert.equal(c.maxAge, 30 * 86400)
        jar.set(c.name, c.value)
      }
    }
    const result = await response.json()
    if (status !== 200) assert.deepEqual(Object.keys(result), ['error'])
    return result
  }
  async function buyer() {
    const account = await call(create)
    const headers = { [workspaceHeader]: account.workspaceId }
    return { ...account, headers, write: (body, status) => call(body, status, headers) }
  }
  return { env, jar, store, send, call, buyer, reads: () => reads }
}

describe('Workspace API', { concurrency: availableParallelism() }, () => {
  it('never grants owner access through a demo session or an approval URL', async (t) => {
    const { call, jar, reads } = await setup(t)
    jar.set('__Host-santa-review', random())
    await call(load, 401)
    await call({ action: 'login', code: 'invalid' }, 401)
    await call({ action: 'preview', workspaceId: random(), id: 'invalid', token: 'invalid' }, 404)
    await call({ action: 'erase', code: random() }, 401)
    assert.equal(reads(), 0)
  })
  it('issues the access code once and the workspace identifier on owner views', async (t) => {
    const { call, jar, store, buyer } = await setup(t)
    const { code, workspace, workspaceId } = await buyer()
    assert.match(code, /^[a-f0-9]{64}$/)
    assert.equal(code, jar.get(cookie))
    assert.equal(workspaceId, hash(code))
    assert.equal(workspace.name, create.name)
    assert.deepEqual(await call(load), { workspaceId, workspace })
    const record = await store.readRegister(workspaceId)
    assert.equal(JSON.stringify(record.data).includes(code), false)
    await call({ action: 'logout' })
    await call(load, 401)
    await call({ action: 'login', code: random() }, 401)
    assert.deepEqual(await call({ action: 'login', code }), { workspaceId, workspace })
  })
  it('refuses an absent or stale workspace tab before any owner write', async (t) => {
    const { call, buyer, reads } = await setup(t)
    const first = await buyer()
    const next = await call({ ...create, name: 'Unrelated company' })
    const count = reads()
    for (const body of [
      add,
      { action: 'erase', code: next.code },
      { action: 'reissue', id: '1'.repeat(32) },
      { action: 'revoke', id: '2'.repeat(32) },
      { action: 'compare', csv: budgets.budgetTemplate },
    ]) {
      await call(body, 401)
      await first.write(body, 401)
    }
    await first.write({ action: 'logout' }, 401)
    assert.equal(reads(), count)
    assert.deepEqual((await call(load)).workspace, next.workspace)
    assert.equal((await call({ action: 'login', code: first.code })).workspace.campaigns.length, 0)
  })
  it('requires explicit confirmation and prevents stale writes from reviving an erased workspace', async (t) => {
    const { call, buyer, jar, store } = await setup(t)
    const { code, workspaceId, write } = await buyer()
    const { guest } = await write(add)
    const before = await store.readRegister(workspaceId)
    const rejection = await write({ action: 'erase', code: random() }, 403)
    assert.ok(!JSON.stringify(rejection).includes(code))
    assert.deepEqual(await write({ action: 'erase', code }), {})
    assert.equal(jar.size, 0)
    await call({ action: 'login', code }, 401)
    await call({ action: 'preview', ...guest }, 404)
    await call({ action: 'decide', ...guest, decision }, 404)
    jar.set(cookie, code)
    await call(load, 401)
    await write(add, 401)
    await write({ action: 'erase', code }, 401)
    await call({ action: 'decide', ...guest, decision }, 404)
    assert.deepEqual((await store.readRegister(workspaceId)).data, { erased: true })
    await assert.rejects(
      store.writeRegister(workspaceId, before.data, before.version),
      store.RegisterConflict,
    )
  })
  it('does not disclose other campaigns, grant self-approval or allow a second decision', async (t) => {
    const { call, buyer } = await setup(t)
    const { code, workspaceId, write } = await buyer()
    const { guest } = await write(add)
    await write({ action: 'add', plan: { ...plan, campaignId: '1000', name: 'Other campaign' } })
    assert.equal(guest.workspaceId, workspaceId)
    const preview = await call({ action: 'preview', ...guest })
    assert.deepEqual(Object.keys(preview), ['approval'])
    assert.ok(!JSON.stringify(preview).includes('Other campaign'))
    await call({ action: 'decide', ...guest, decision }, 403)
    await write({ action: 'logout' })
    await call({ action: 'decide', ...guest, decision })
    await call({ action: 'preview', ...guest }, 404)
    await call({ action: 'decide', ...guest, decision }, 404)
    const owner = await call({ action: 'login', code })
    assert.equal(owner.workspace.campaigns.find((item) => item.id === guest.id).status, 'approved')
    assert.ok(!JSON.stringify(owner).includes(guest.token))
  })
  it('preserves the exact UTF-8 digest including the initial byte-order mark', async (t) => {
    const { buyer, call } = await setup(t)
    const { code, write } = await buyer()
    const { guest } = await write(add)
    // An unrelated signed-in workspace can still review the invited campaign.
    await call({ ...create, name: 'Approving team' })
    await call({ action: 'decide', ...guest, decision })
    await call({ action: 'login', code })
    const csv = '\ufeff' + budgets.budgetTemplate
    const { workspace } = await write({ action: 'compare', csv })
    assert.equal(workspace.checks[0].digest, hash(csv))
    assert.deepEqual(workspace.checks[0].rows[0].reasons, [])
  })
  it('allows exactly one decision when eight reviewers submit together', async (t) => {
    const { buyer, send, jar } = await setup(t)
    const { write } = await buyer()
    const { guest } = await write(add)
    jar.clear()
    const replies = await Promise.all(
      Array.from({ length: 8 }, () => send({ action: 'decide', ...guest, decision })),
    )
    assert.equal(replies.filter((r) => r.status === 200).length, 1)
    assert.ok(replies.every((r) => [200, 404, 409].includes(r.status)))
  })
  it('invalidates old approval links on reissue and revocation', async (t) => {
    const { call, buyer } = await setup(t)
    const { write } = await buyer()
    const { guest } = await write(add)
    const replacement = await write({ action: 'reissue', id: guest.id })
    await call({ action: 'preview', ...guest }, 404)
    await call({ action: 'preview', ...replacement.guest })
    await write({ action: 'revoke', id: guest.id })
    await call({ action: 'preview', ...replacement.guest }, 404)
  })
  it('rejects malformed or ambiguous payloads before looking up any records', async (t) => {
    const { call, reads } = await setup(t)
    for (const body of [
      '{"action":"load","action":"create","name":"x"}',
      '{"action":"load","act\\u0069on":"create","name":"x"}',
      '{"action":"add","plan":{"cents":1,"cents":2}}',
      '{"action":"load","unused":1}',
      '{"action":"add","plan":{"cents":1.01}}',
      '{"action":"load"}{}',
      '[]',
      '{"action":"create","name":"\\ud800"}',
    ])
      await call(body, 400)
    assert.equal(reads(), 0)
  })
  it('checks same-origin JSON, the intent header, and the absence of URL parameters', async (t) => {
    const { call, reads } = await setup(t)
    for (const extra of [
      { origin: 'https://other.invalid' },
      { 'x-santashield': 'preview' },
      { 'sec-fetch-site': 'cross-site' },
      { 'content-type': 'text/plain' },
      { origin: '' },
    ])
      await call(create, 403, extra)
    await call(create, 403, {}, '?extra=1')
    assert.equal(reads(), 0)
  })
  it('bounds request and CSV sizes and rejects invalid imports', async (t) => {
    const { buyer, call } = await setup(t)
    const { write } = await buyer()
    await write({ action: 'compare', csv: 'a'.repeat(512 * 1024 + 1) }, 413)
    await call({ action: 'compare', csv: 'b'.repeat(1300000) }, 413)
    await write({ action: 'compare', csv: 'not csv' }, 422)
  })
  it('limits concurrent workspace creation across the same client', async (t) => {
    const { send, call, store } = await setup(t)
    const attempts = await Promise.all(
      Array.from({ length: 18 }, (_, i) =>
        send(create, {
          'x-forwarded-for': '192.0.2.' + i,
          'x-vercel-forwarded-for': '192.0.2.' + i,
        }),
      ),
    )
    assert.ok(attempts.filter((r) => r.status === 200).length <= 12)
    assert.ok(attempts.every((r) => [200, 409, 429].includes(r.status)))
    const key = hash('SantaShield workspace creation quota v1')
    // Under load a competing worker may lose all CAS attempts. Fill only any remaining slots.
    for (let count = attempts.filter((r) => r.status === 200).length; count < 12; count++)
      await call(create)
    await call(create, 429)
    const { data } = await store.readRegister(key)
    assert.equal(data.total, 12)
    assert.deepEqual(Object.values(data.clients), [12])
  })
  it('rejects over-quota globally and resets the same bounded record on the next UTC day', async (t) => {
    const { call, store } = await setup(t)
    const key = hash('SantaShield workspace creation quota v1')
    await store.writeRegister(
      key,
      { day: new Date().toISOString().slice(0, 10), total: 500, clients: {} },
      null,
    )
    await call(create, 429)
    const record = await store.readRegister(key)
    await store.writeRegister(key, { day: '2000-01-01', total: 500, clients: {} }, record.version)
    await call(create)
    const { data } = await store.readRegister(key)
    assert.equal(data.total, 1)
    assert.equal(Object.keys(data.clients).length, 1)
    assert.ok(!JSON.stringify(data).includes('127.0.0.1'))
  })
  it('fails closed without a trusted client address or a configured backend', async (t) => {
    const { call, env } = await setup(t)
    env.SANTA_HOSTED = '0'
    await call(create, 404)
    env.SANTA_HOSTED = '1'
    env.VERCEL = '1'
    await call(create, 503, { 'x-forwarded-for': '192.0.2.3' })
    await call(create, 503, { 'x-vercel-forwarded-for': 'not an address' })
    await call(create, 200, { 'x-vercel-forwarded-for': '192.0.2.1' })
    env.SANTA_SESSION_SECRET = 'short'
    await call(create, 503)
  })
})
