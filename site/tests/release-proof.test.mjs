import assert from 'node:assert/strict'
import { createHash, createPublicKey, randomBytes, verify } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import ts from 'typescript'
import { canonical } from '../lib/proof.ts'
import * as ledger from '../lib/release-engine.ts'
import { newRegister, addCampaign, decide, reconcile } from '../lib/register-engine.ts'

const require = createRequire(import.meta.url)
const random = () => randomBytes(32).toString('hex')

// Inject a separate, throwaway environment into each case. Never load actual deployment keys.
async function compile(path) {
  const source = await readFile(new URL(path, import.meta.url), 'utf8')
  const code = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
  }).outputText
  return (env, dependencies) => {
    const exports = {}
    const resolve = (name) => {
      if (name === 'server-only') return {}
      if (Object.hasOwn(dependencies, name)) return dependencies[name]
      assert.equal(name, 'node:crypto')
      return require(name)
    }
    new Function('require', 'process', 'exports', code)(resolve, { env }, exports)
    return exports
  }
}

const [makeSigner, makeRoute] = await Promise.all([
  compile('../lib/release-proof.ts'),
  compile('../app/workspace/public-key/route.ts'),
])

function services(secret = random(), mode = '1') {
  const env = { SANTA_SESSION_SECRET: secret, SANTA_HOSTED: mode }
  const signer = makeSigner(env, { './proof': { canonical }, './release-engine': ledger })
  const route = makeRoute(env, { '../../../lib/release-proof': signer })
  return { ...signer, ...route }
}

function valid({ payload, signature, public_key }, pin) {
  const key = createPublicKey({
    key: { kty: 'OKP', crv: 'Ed25519', x: Buffer.from(pin, 'hex').toString('base64url') },
    format: 'jwk',
  })
  return (
    public_key === pin &&
    verify(null, Buffer.from(canonical(payload)), key, Buffer.from(signature, 'hex'))
  )
}

function sample() {
  // Fixed SHA-256 values were computed with Python's santashield.verify.canonical
  // to check escaped non-ASCII text and both halves of a supplementary character.
  const event = {
    action: 'setLimit',
    requestId: '1'.repeat(32),
    index: 1,
    previous: '0'.repeat(64),
    at: '2025-01-25T12:00:00.000Z',
    client: 'Café 冬 🎄',
    currency: 'USD',
    limitCents: 500000,
    hash: 'c21d645af248cb48850ee4fa90177e48bbe7086a2b7dae6be5e7fd53866b28fb',
  }
  return {
    kind: 'santashield-release-v1',
    workspaceHash: 'a'.repeat(64),
    at: '2025-01-25T12:01:00.000Z',
    events: [event],
    tip: event.hash,
    reservedCents: 0,
    uncertainCents: 0,
    confirmedCents: 0,
    remainingCents: 500000,
  }
}

describe('release public key', { concurrency: availableParallelism() }, () => {
  it('exposes only the raw public key and never caches it across rotations', async () => {
    const secret = random()
    const { releasePublicKey, GET } = services(secret)
    const key = releasePublicKey()
    assert.match(key, /^[0-9a-f]{64}$/)
    assert.notEqual(key, secret)
    assert.equal(services(secret).releasePublicKey(), key)
    assert.notEqual(services().releasePublicKey(), key)
    const response = GET()
    assert.equal(response.status, 200)
    assert.match(response.headers.get('Cache-Control'), /no-store/)
    assert.deepEqual(await response.json(), { public_key: key })
  })

  it('has no local or sample signing fallback', async () => {
    for (const secret of ['', ' ', 'a'.repeat(31)]) {
      const invalid = services(secret)
      assert.throws(invalid.releasePublicKey)
      assert.throws(() => invalid.signRelease(sample()), /Release signing unavailable/)
      assert.equal(invalid.GET().status, 503)
      assert.equal(await invalid.GET().text(), '')
    }
    const offline = services(random(), '0')
    assert.throws(offline.releasePublicKey)
    assert.throws(() => offline.signRelease(sample()), /Release signing unavailable/)
    assert.equal(offline.GET().status, 404)
  })
})

describe('release signatures', { concurrency: availableParallelism() }, () => {
  it('exports only the evidence needed to replay a stored release', () => {
    const workspaceId = random()
    const client = 'Café 冬 🎄'
    const r = newRegister('Private workspace name')
    const row = {
      accountId: '1234567',
      campaignId: '9999978',
      name: 'Holiday campaign',
      basis: 'lifetime',
      currency: 'USD',
      cents: 154000,
    }
    const { campaign, token } = addCampaign(r, { ...row, client, validThrough: '2099-01-01' })
    const linkHash = r.links[campaign.id]
    decide(r, campaign.id, token, {
      result: 'approved',
      by: 'Private reviewer',
      note: 'Secret note',
    })
    const check = reconcile(r, [row], random())
    const request = () => randomBytes(16).toString('hex')
    const reservationId = request()
    for (const action of [
      { action: 'setLimit', requestId: request(), client, currency: 'USD', limitCents: 500000 },
      { action: 'reserve', requestId: reservationId, campaignId: campaign.id, checkId: check.id },
      { action: 'dispatch', requestId: request(), reservationId },
      {
        action: 'settle',
        requestId: request(),
        reservationId,
        outcome: 'confirmed',
        reference: 'Rückzahlung 確認',
      },
    ])
      ledger.applyRelease(r, action)
    const { signRelease, releasePublicKey } = services()
    const audit = signRelease(ledger.auditPayload(r, workspaceId))
    assert.ok(valid(audit, releasePublicKey()))
    assert.equal(audit.payload.confirmedCents, row.cents)
    assert.equal(audit.payload.remainingCents, 346000)
    for (const privateValue of [
      workspaceId,
      r.name,
      token,
      linkHash,
      'Private reviewer',
      'Secret note',
    ])
      assert.ok(!JSON.stringify(audit).includes(privateValue))
  })

  it('signs a detached snapshot using the same bytes as the Python verifier', async () => {
    const secret = random()
    const { signRelease, GET } = services(secret)
    const payload = sample()
    const audit = signRelease(payload)
    const pin = (await GET().json()).public_key
    assert.deepEqual(Object.keys(audit).sort(), ['payload', 'public_key', 'signature'])
    assert.deepEqual(audit.payload, payload)
    assert.match(audit.signature, /^[0-9a-f]{128}$/)
    assert.equal(
      createHash('sha256').update(canonical(audit.payload)).digest('hex'),
      '45407bc35d4e370466a2c5c44aa5c94524a68022500fcd84a98dea2ed9a8bb70',
    )
    assert.ok(!JSON.stringify(audit).includes(secret))
    assert.ok(valid(JSON.parse(JSON.stringify(audit)), pin))
    assert.equal(
      signRelease(Object.fromEntries(Object.entries(payload).reverse())).signature,
      audit.signature,
    )
    payload.events[0].client = 'Modified caller copy'
    assert.ok(valid(audit, pin))
    assert.equal(audit.payload.events[0].client, sample().events[0].client)
  })

  it('rejects tampered snapshots, signatures, unexpected issuers and swapped public keys', () => {
    const { signRelease, releasePublicKey } = services()
    const audit = signRelease(sample())
    const pin = releasePublicKey()
    const other = services()
    for (const edit of [
      (a) => a.payload.events[0].limitCents++,
      (a) => (a.payload.at = '2025-01-25T12:02:00.000Z'),
      (a) => (a.payload.workspaceHash = random()),
      (a) => a.payload.remainingCents--,
      (a) => (a.payload.tip = random()),
      (a) => (a.signature = '0'.repeat(128)),
      (a) => (a.public_key = other.releasePublicKey()),
    ]) {
      const modified = structuredClone(audit)
      edit(modified)
      assert.equal(valid(modified, pin), false)
    }
    assert.equal(valid(other.signRelease(sample()), pin), false)
  })

  it('refuses credentials, unrecognized schemas, non-integer amounts and broken ledgers', () => {
    const { signRelease } = services()
    for (const edit of [
      (p) => (p.kind = 'publisher-approval'),
      (p) => (p.links = { token: random() }),
      (p) => (p.events[0].code = random()),
      (p) => (p.workspaceHash = 'short'),
      (p) => (p.events[0].previous = random()),
      (p) => (p.at = 'not a date'),
      (p) => (p.tip = random()),
      (p) => (p.events = []),
      (p) => p.remainingCents--,
      (p) => (p.confirmedCents = 0.1),
      (p) => (p.reservedCents = Infinity),
      (p) => (p.uncertainCents = Number.MAX_SAFE_INTEGER + 1),
    ]) {
      const payload = sample()
      edit(payload)
      assert.throws(() => signRelease(payload))
    }
  })
})
