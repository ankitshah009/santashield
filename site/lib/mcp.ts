import { callTool, tools } from './grok-tools.ts'

const versions = ['2025-11-25', '2025-06-18', '2025-03-26']
const maxBytes = 16 * 1024
const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' }
type Id = string | number
type Data = Record<string, unknown>

function object(value: unknown): value is Data {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function error(id: Id | null, code: number, message: string, status = 200) {
  return Response.json({ jsonrpc: '2.0', id, error: { code, message } }, { status, headers })
}

function dispatch(input: unknown): Response {
  const invalid = () => error(null, -32600, 'Invalid request', 400)
  const accepted = () => new Response(null, { status: 202, headers })
  if (!object(input) || input.jsonrpc !== '2.0') return invalid()
  const { id, method, params = {} } = input
  if (
    id !== undefined &&
    typeof id !== 'string' &&
    !(typeof id === 'number' && Number.isSafeInteger(id))
  )
    return invalid()

  // We never initiate requests. Acknowledge incoming responses and notifications
  // without invoking a tool or retaining any state between HTTP requests.
  if ('result' in input || 'error' in input) {
    if (id === undefined || method !== undefined || 'params' in input) return invalid()
    if (object(input.result) && !('error' in input)) return accepted()
    if (
      object(input.error) &&
      !('result' in input) &&
      Number.isSafeInteger(input.error.code) &&
      typeof input.error.message === 'string'
    )
      return accepted()
    return invalid()
  }
  if (typeof method !== 'string' || !method) return invalid()
  if (id === undefined) return object(params) ? accepted() : invalid()
  const result = (result: Data) => Response.json({ jsonrpc: '2.0', id, result }, { headers })
  const badParams = () => error(id, -32602, 'Invalid parameters')
  if (!object(params)) return badParams()

  switch (method) {
    case 'initialize': {
      const { protocolVersion, clientInfo, capabilities } = params
      if (
        typeof protocolVersion !== 'string' ||
        !protocolVersion ||
        !object(capabilities) ||
        !object(clientInfo) ||
        typeof clientInfo.name !== 'string' ||
        typeof clientInfo.version !== 'string'
      )
        return badParams()
      return result({
        protocolVersion: versions.includes(protocolVersion) ? protocolVersion : versions[0],
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: 'santashield', version: '1.0.0' },
        instructions:
          'Compare fixed, synthetic scenarios. These tools cannot access private data, spend money or execute changes.',
      })
    }
    case 'ping':
      return result({})
    case 'tools/list':
      if (params.cursor !== undefined) return badParams()
      return result({ tools })
    case 'tools/call': {
      const { name, arguments: args } = params
      if (typeof name !== 'string' || (args !== undefined && !object(args)) || 'task' in params)
        return badParams()
      if (!tools.some((tool) => tool.name === name)) return error(id, -32602, 'Unknown tool')
      try {
        const output = callTool(name, args)
        return result({
          content: [{ type: 'text', text: JSON.stringify(output) }],
          structuredContent: output,
        })
      } catch (cause) {
        if (!(cause instanceof TypeError)) return error(id, -32603, 'Example unavailable')
        return result({
          isError: true,
          content: [
            { type: 'text', text: 'Provide only a scenario from the tool’s input schema.' },
          ],
        })
      }
    }
    default:
      return error(id, -32601, 'Method not found')
  }
}

function validOrigin(request: Request) {
  const origin = request.headers.get('origin')
  if (origin === null) return true
  // Match proxy.ts even when Next rewrites the request URL to an internal address.
  const host = request.headers.get('host') ?? new URL(request.url).host
  const local = /^(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/.test(host)
  return (
    (local || /^[a-z0-9.-]+$/i.test(host)) && origin === (local ? 'http://' : 'https://') + host
  )
}

export async function handleMcp(request: Request, hosted: boolean): Promise<Response> {
  if (!hosted) return new Response(null, { status: 404, headers })
  if (!validOrigin(request)) return new Response(null, { status: 403, headers })
  const version = request.headers.get('mcp-protocol-version')
  if (version !== null && !versions.includes(version))
    return error(null, -32600, 'Unsupported MCP protocol version', 400)
  if (request.method !== 'POST')
    return new Response(null, { status: 405, headers: { ...headers, Allow: 'POST' } })
  const type = request.headers.get('content-type')?.split(';')[0].trim().toLowerCase()
  if (type !== 'application/json' || request.headers.has('content-encoding'))
    return error(null, -32600, 'Expected uncompressed application/json', 415)
  const accept = request.headers.get('accept') ?? '*/*'
  if (
    !accept
      .toLowerCase()
      .split(',')
      .some((entry) => {
        const [media, ...options] = entry.split(';').map((part) => part.trim())
        return (
          ['application/json', 'application/*', '*/*'].includes(media) &&
          !options.some((option) => /^q=0(?:\.0*)?$/.test(option))
        )
      })
  )
    return error(null, -32600, 'This endpoint returns application/json', 406)

  const oversized = () => error(null, -32600, 'Request exceeds 16 KiB', 413)
  const length = request.headers.get('content-length')
  if (length !== null && !/^\d+$/.test(length))
    return error(null, -32600, 'Invalid content length', 400)
  if (Number(length) > maxBytes) return oversized()
  if (!request.body || request.body.locked || request.bodyUsed)
    return error(null, -32700, 'Missing JSON body', 400)
  const reader = request.body.getReader()
  let input: unknown
  try {
    const bytes = new Uint8Array(maxBytes)
    let size = 0
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      if (size + value.byteLength > maxBytes) {
        void reader.cancel().catch(() => {})
        return oversized()
      }
      bytes.set(value, size)
      size += value.byteLength
    }
    input = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.subarray(0, size)))
  } catch {
    return error(null, -32700, 'Invalid UTF-8 JSON', 400)
  } finally {
    reader.releaseLock()
  }
  return dispatch(input)
}
