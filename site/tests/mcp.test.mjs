import assert from 'node:assert/strict'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import { GET, POST } from '../app/mcp/route.ts'
import { handleMcp } from '../lib/mcp.ts'

const url = 'https://demo.example/mcp'
const request = (body, headers = {}, endpoint = url) =>
  new Request(endpoint, {
    method: 'POST',
    headers: {
      'content-type': 'application/json; charset=utf-8',
      accept: 'application/json, text/event-stream',
      ...headers,
    },
    body,
    duplex: 'half',
  })
const send = (body, headers) => handleMcp(request(JSON.stringify(body), headers), true)
const rpc = (method, params, id = 0) => ({ jsonrpc: '2.0', id, method, params })
const ping = rpc('ping')
const invoke = (name, args) => rpc('tools/call', { name, arguments: args })
const max = 16 * 1024

describe('Stateless MCP transport', { concurrency: availableParallelism() }, () => {
  it('enables both route handlers only in hosted mode', async () => {
    const before = process.env.SANTA_HOSTED
    const calls = []
    try {
      for (const hosted of ['0', '1']) {
        process.env.SANTA_HOSTED = hosted
        calls.push(GET(new Request(url)), POST(request(JSON.stringify(ping))))
      }
    } finally {
      if (before === undefined) delete process.env.SANTA_HOSTED
      else process.env.SANTA_HOSTED = before
    }
    const responses = await Promise.all(calls)
    assert.deepEqual(
      responses.map((r) => r.status),
      [404, 404, 405, 200],
    )
    assert.equal(responses[2].headers.get('allow'), 'POST')
  })

  for (const version of ['2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05']) {
    it('negotiates ' + version + ' or offers the newest supported version', async () => {
      const response = await send(
        rpc(
          'initialize',
          {
            protocolVersion: version,
            clientInfo: { name: 'demo', version: '1' },
            capabilities: {},
          },
          'init',
        ),
      )
      assert.equal(response.status, 200)
      assert.equal(response.headers.get('mcp-session-id'), null)
      assert.equal(response.headers.get('set-cookie'), null)
      assert.equal(response.headers.get('cache-control'), 'no-store')
      const { id, result } = await response.json()
      assert.equal(id, 'init')
      assert.equal(result.protocolVersion, version === '2024-11-05' ? '2025-11-25' : version)
      assert.deepEqual(result.capabilities, { tools: { listChanged: false } })
      assert.equal(result.serverInfo.name, 'santashield')
    })
  }

  it('acknowledges notifications and client responses with empty 202 replies', async () => {
    for (const notice of [
      { method: 'notifications/initialized' },
      { method: 'notifications/cancelled', params: { requestId: 7 } },
      { method: 'tools/call', params: { name: 'unknown' } },
      { id: 9, result: {} },
      { id: 10, error: { code: -32601, message: 'Method not found' } },
    ]) {
      const reply = await send({ jsonrpc: '2.0', ...notice })
      assert.equal(reply.status, 202)
      assert.equal(await reply.text(), '')
    }
  })

  it('answers ping, checks the protocol header and preserves a zero id', async () => {
    for (const version of ['2025-11-25', '2025-06-18', '2025-03-26']) {
      const response = await send(ping, { 'mcp-protocol-version': version })
      assert.deepEqual(await response.json(), { jsonrpc: '2.0', id: 0, result: {} })
    }
    assert.equal((await send(ping, { 'mcp-protocol-version': 'bogus' })).status, 400)
  })

  it('lists only the two read-only tools without depending on session credentials', async () => {
    const reply = await send(rpc('tools/list'), {
      cookie: 'marker=private-value',
      authorization: 'Bearer ignored-value',
    })
    const {
      result: { tools },
    } = await reply.json()
    assert.deepEqual(tools.map((tool) => tool.name).sort(), [
      'check_campaign_budget',
      'check_gift_order',
    ])
    assert.ok(tools.every((tool) => tool.annotations.readOnlyHint))
    assert.doesNotMatch(JSON.stringify(tools), /private-value|ignored-value/)
  })

  for (const [name, scenarios] of [
    ['check_gift_order', ['payee', 'monthly', 'extra_zero', 'original']],
    ['check_campaign_budget', ['overrun', 'original']],
  ]) {
    for (const scenario of scenarios) {
      it(name + ' returns equivalent text and structured data for ' + scenario, async () => {
        const response = await send(invoke(name, { scenario }))
        const { result } = await response.json()
        assert.deepEqual(result.content, [
          { type: 'text', text: JSON.stringify(result.structuredContent) },
        ])
        assert.equal(result.structuredContent.scenario, scenario)
        assert.equal(
          result.structuredContent.decision,
          scenario === 'original' ? 'MATCH' : 'BLOCKED',
        )
        assert.equal(result.structuredContent.synthetic, true)
        assert.equal(result.structuredContent.executed, false)
      })
    }
  }

  it('returns safe protocol errors without echoing unknown names or private inputs', async () => {
    for (const [message, code] of [
      [rpc('private-action'), -32601],
      [rpc('initialize', {}), -32602],
      [rpc('tools/list', { cursor: 'private-marker' }), -32602],
      [invoke('private-tool', {}), -32602],
      [invoke('check_gift_order', []), -32602],
    ]) {
      const reply = await send(message)
      const body = await reply.json()
      assert.equal(body.id, 0)
      assert.equal(body.error.code, code)
      assert.doesNotMatch(JSON.stringify(body), /private-/)
    }
    for (const args of [
      { scenario: 'private-input' },
      { scenario: 'payee', extra: 'private-data' },
    ]) {
      const reply = await send(invoke('check_gift_order', args))
      const { result } = await reply.json()
      assert.equal(result.isError, true)
      assert.doesNotMatch(JSON.stringify(result), /private-/)
    }
  })

  it('allows server clients and matching browser origins, including a rewritten Next URL', async () => {
    assert.equal((await send(ping)).status, 200)
    assert.equal((await send(ping, { origin: 'https://demo.example' })).status, 200)
    const rewritten = request(
      JSON.stringify(ping),
      { host: 'demo.example', origin: 'https://demo.example' },
      'http://localhost:3000/mcp',
    )
    assert.equal((await handleMcp(rewritten, true)).status, 200)
    for (const origin of ['', 'null', 'http://demo.example', 'https://demo.example.other']) {
      assert.equal((await send(ping, { origin })).status, 403)
      assert.equal((await handleMcp(new Request(url, { headers: { origin } }), true)).status, 403)
    }
  })

  it('rejects unsupported media, malformed JSON, invalid UTF-8 and invalid envelopes', async () => {
    assert.equal((await send(ping, { 'content-type': 'text/plain' })).status, 415)
    assert.equal((await send(ping, { 'content-encoding': 'gzip' })).status, 415)
    assert.equal((await send(ping, { accept: 'text/event-stream' })).status, 406)
    for (const body of ['{', new Uint8Array([0xff]), null]) {
      const reply = await handleMcp(request(body), true)
      assert.equal(reply.status, 400)
      assert.equal((await reply.json()).error.code, -32700)
    }
    for (const input of [
      null,
      [ping],
      { ...ping, id: null },
      { ...ping, id: 1.5 },
      { ...ping, result: {} },
      { ...ping, jsonrpc: '1.0' },
    ]) {
      const reply = await send(input)
      assert.equal(reply.status, 400)
      assert.equal((await reply.json()).error.code, -32600)
    }
  })

  it('limits the actual UTF-8 bytes even when Content-Length is absent or understated', async () => {
    const exact = JSON.stringify(ping).padEnd(max, ' ')
    assert.equal((await handleMcp(request(exact), true)).status, 200)
    assert.equal((await send(ping, { 'content-length': String(max + 1) })).status, 413)
    assert.equal((await handleMcp(request('🎁'.repeat(max / 4 + 1)), true)).status, 413)
    let cancelled = false
    const chunks = new ReadableStream({
      pull(controller) {
        controller.enqueue(new Uint8Array(4096))
      },
      cancel() {
        cancelled = true
      },
    })
    const reply = await handleMcp(request(chunks, { 'content-length': '1' }), true)
    assert.equal(reply.status, 413)
    assert.equal(cancelled, true)
  })
})
