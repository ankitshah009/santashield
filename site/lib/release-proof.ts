import 'server-only'
import { createPrivateKey, createPublicKey, hkdfSync, sign, type KeyObject } from 'node:crypto'
import { canonical } from './proof'
import { assertAuditPayload } from './release-engine'
import type { SignedAudit } from './release-types'

// Server attestation, scoped to saved campaign releases. Separate HKDF context
// from encrypted register records, login sessions and simulated publisher keys.
function signingKey() {
  const secret = process.env.SANTA_SESSION_SECRET
  if (process.env.SANTA_HOSTED !== '1' || !secret || secret.trim().length < 32)
    throw new Error('Release signing unavailable.')
  const seed = Buffer.from(
    hkdfSync('sha256', secret, 'santashield/hosted-issuer/v1', 'release-proof/ed25519/v1', 32),
  )
  // RFC 8410 Ed25519 PrivateKeyInfo with a nested 32-byte OCTET STRING.
  const der = Buffer.concat([Buffer.from('302e020100300506032b657004220420', 'hex'), seed])
  try {
    return createPrivateKey({ key: der, type: 'pkcs8', format: 'der' })
  } finally {
    seed.fill(0)
    der.fill(0)
  }
}

function publicHex(key: KeyObject): string {
  return createPublicKey(key).export({ type: 'spki', format: 'der' }).subarray(-32).toString('hex')
}

export function releasePublicKey(): string {
  return publicHex(signingKey())
}

/** Only call with a server-built snapshot of a stored workspace ledger. */
export function signRelease(payload: Record<string, unknown>): SignedAudit {
  const snapshot = structuredClone(payload)
  // Replay before signing. Every key in the closed schema is ASCII and nonnumeric.
  // canonical() therefore matches Python's sorted compact ensure_ascii JSON exactly.
  assertAuditPayload(snapshot)
  const message = Buffer.from(canonical(snapshot), 'utf8')
  const key = signingKey()
  return {
    payload: snapshot,
    public_key: publicHex(key),
    signature: sign(null, message, key).toString('hex'),
  }
}
