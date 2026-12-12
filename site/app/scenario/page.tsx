import { connection } from 'next/server'
import { buildReleaseDrill } from '../../lib/release-drill'
import { Scenario } from '../workspace/Releases'

export const metadata = { title: 'Three campaigns, one client limit | SantaShield by Aubric' }

export default async function ScenarioPage() {
  await connection()
  return <Scenario stages={buildReleaseDrill()} />
}
