import { connection } from 'next/server'
import { buildSampleAudit } from '../../lib/release-drill'
import { releasePublicKey } from '../../lib/release-proof'
import Verify from './Verify'

export const metadata = { title: 'Verify a launch audit | SantaShield by Aubric' }
export default async function VerifyPage() {
  await connection()
  let pin = ''
  if (
    process.env.SANTA_HOSTED === '1' &&
    (process.env.SANTA_SESSION_SECRET?.trim().length ?? 0) >= 32
  )
    pin = releasePublicKey()
  return <Verify pin={pin} sample={buildSampleAudit()} />
}
