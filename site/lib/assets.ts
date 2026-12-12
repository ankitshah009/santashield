import 'server-only'
import { readFile } from 'node:fs/promises'
import path from 'node:path'

type Fixture =
  'manifest.json' | 'creative.png' | 'copy.txt' | 'launch.json' | 'example.zip' | 'race.json'
type Audit = {
  phase: 'interrupted' | 'recovered' | 'revoked'
  pool: string
  public_key: string
  signature: string
  [field: string]: unknown
}
type Example = { audit_key: string; run: Audit; recover: Audit; revoke: Audit }

// These names are selected in server code. No URL parameters reach the filesystem here.
export async function fixture(name: Fixture): Promise<Buffer> {
  return readFile(path.join(process.cwd(), 'fixtures', name))
}

export async function raceExample(): Promise<Example> {
  return JSON.parse((await fixture('race.json')).toString('utf8')) as Example
}
