// The selected files are read locally. No form data is uploaded.
import {
  check,
  clearance,
  envelope,
  exact,
  hashes,
  payloadFields,
  settingsFields,
  sha256,
  validateSettings,
  type Settings,
} from './proof'

type Inputs = { manifest: Blob; creative: Blob; copy: Blob; settings: Blob; publicKey: string }

async function bytes(file: Blob, limit = Infinity) {
  check(file instanceof Blob && file.size > 0 && file.size <= limit)
  const data = await file.arrayBuffer()
  check(data.byteLength === file.size)
  return data
}

function utf8(data: ArrayBuffer) {
  // Keep a BOM. JSON must reject it, and the copy hash must count it.
  return new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(data)
}

async function readJSON(file: Blob, manifest: boolean) {
  const raw = utf8(await bytes(file, 65536))
  const value: unknown = JSON.parse(raw)
  exact(value, manifest ? envelope : settingsFields)
  if (manifest) exact(value.payload, payloadFields)
  // The schemas have fixed counts of scalar leaves. Count separators outside
  // strings to catch duplicate keys that JSON.parse would silently overwrite.
  const syntax = raw.replace(/"(?:[^"\\]|\\[\s\S])*"/g, '')
  const count = manifest ? envelope.length + payloadFields.length : settingsFields.length
  check(!/[^{}\s:,\d-]/.test(syntax) && syntax.split(':').length === count + 1)
  return value
}

async function approved(file: Blob, pin: string) {
  const receipt = await readJSON(file, true)
  check(typeof receipt.signature === 'string' && /^[0-9a-f]{128}$/.test(receipt.signature))
  check(receipt.public_key === pin.toLowerCase())
  return clearance(receipt, pin)
}

async function settings(file: Blob): Promise<Settings> {
  const value = await readJSON(file, false)
  validateSettings(value)
  return value
}

async function copyHash(file: Blob) {
  const data = await bytes(file, 40000)
  check([...utf8(data)].length <= 10000)
  return sha256(data)
}

export async function verifyLaunchFiles(input: Inputs) {
  try {
    const [original, launch] = await Promise.all([
      approved(input.manifest, input.publicKey),
      settings(input.settings),
    ])
    const [creative_sha256, copy_sha256] = await Promise.all([
      bytes(input.creative).then(sha256),
      copyHash(input.copy),
    ])
    const current = { ...launch, creative_sha256, copy_sha256 }
    const differences = [...settingsFields, ...hashes]
      .filter((field) => original[field] !== current[field])
      .map((field) => ({ field, approved: original[field], current: current[field] }))
    return { matched: differences.length === 0, differences }
  } catch {
    throw new Error(
      'Could not verify this export. Check the trusted key, signed manifest and file formats.',
    )
  }
}
