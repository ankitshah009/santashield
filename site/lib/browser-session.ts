// A hosted demo has no durable publisher database. Keep only the encrypted
// checkpoint here. The server authenticates it on every read, edit and proof.
const prefix = 'santashield:review:'
type Saved = { revision: number; checkpoint: string; expires_at: number }

function saved(key: string): Saved | null {
  const raw = localStorage.getItem(key)
  if (!raw) return null
  try {
    const item: Saved = JSON.parse(raw)
    if (
      Number.isSafeInteger(item.revision) &&
      typeof item.checkpoint === 'string' &&
      Number.isSafeInteger(item.expires_at) &&
      item.expires_at * 1000 > Date.now()
    )
      return item
  } catch {
    // Damaged data must never turn into a fresh campaign in an existing tab.
  }
  return null
}

function awaitChange(key: string, revision: unknown, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const cleanup = () => {
      clearTimeout(timer)
      removeEventListener('storage', notify)
      signal.removeEventListener('abort', abort)
    }
    const wake = () => {
      cleanup()
      resolve()
    }
    const abort = () => {
      cleanup()
      reject(signal.reason)
    }
    const notify = (event: StorageEvent) => {
      if (event.key === key || event.key === null) wake()
    }
    const timer = setTimeout(wake, 18000)
    addEventListener('storage', notify)
    signal.addEventListener('abort', abort, { once: true })
    // Recheck after subscribing, in case the other tab just saved.
    if (signal.aborted) abort()
    else if (saved(key)?.revision !== revision) wake()
  })
}

export async function reviewRequest(
  route: string,
  body: object,
  signal?: AbortSignal,
): Promise<Response> {
  const limit = AbortSignal.timeout(36000)
  const active = signal ? AbortSignal.any([signal, limit]) : limit
  const send = (payload: object) =>
    fetch('/api/' + route, {
      method: 'POST',
      redirect: 'error',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-SantaShield': 'preview' },
      body: JSON.stringify(payload),
      signal: active,
    })
  if (
    document.body.dataset.hosted !== 'true' ||
    !['start', 'act', 'read', 'sync', 'proof'].includes(route)
  )
    return send(body)

  const { session_id, revision } = body as { session_id?: string; revision?: number }
  if (route !== 'start' && !(session_id && /^[a-f0-9]{32}$/.test(session_id))) {
    return Response.json({ detail: 'Unknown review. Start a new campaign.' }, { status: 404 })
  }
  const key = prefix + session_id
  const transact = async () => {
    const checkpoint = route === 'start' ? undefined : saved(key)?.checkpoint
    if (route !== 'start' && !checkpoint) {
      return Response.json(
        { detail: 'This review has expired or belongs to another browser.' },
        { status: 404 },
      )
    }
    const response = await send({ ...body, checkpoint })
    if (!response.ok || (route !== 'start' && route !== 'act')) return response
    const next: Saved & { session_id: string } = await response.clone().json()
    active.throwIfAborted()
    if (
      !/^[a-f0-9]{32}$/.test(next.session_id) ||
      typeof next.checkpoint !== 'string' ||
      (route === 'act' && next.session_id !== session_id)
    )
      throw new Error('Invalid checkpoint')
    const value: Saved = {
      revision: next.revision,
      checkpoint: next.checkpoint,
      expires_at: next.expires_at,
    }
    localStorage.setItem(prefix + next.session_id, JSON.stringify(value))
    return response
  }
  try {
    if (route === 'start') {
      for (let index = localStorage.length - 1; index >= 0; index--) {
        const name = localStorage.key(index)
        if (name?.startsWith(prefix) && !saved(name)) localStorage.removeItem(name)
      }
    }
    if (route === 'sync') await awaitChange(key, revision, active)
    // Read the latest checkpoint inside the lock so simultaneous changes from
    // tabs in this browser are checked against the latest saved revision.
    if (route === 'act') {
      if (!navigator.locks) {
        return Response.json(
          { detail: 'Use a browser with Web Locks support to edit safely.' },
          { status: 409 },
        )
      }
      return await navigator.locks.request(key, { signal: active }, transact)
    }
    return await transact()
  } catch (error) {
    if (
      error instanceof DOMException &&
      ['QuotaExceededError', 'SecurityError'].includes(error.name)
    ) {
      return Response.json(
        { detail: 'Browser storage is unavailable. Allow site storage or clear old reviews.' },
        { status: 409 },
      )
    }
    throw error
  }
}
