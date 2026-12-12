import { createHash, generateKeyPairSync, randomBytes, sign } from 'node:crypto'
import { parseBudgets } from './budget-import.ts'
import { canonical } from './proof.ts'
import {
  addCampaign,
  decide,
  newRegister,
  reconcile,
  releaseInputs,
  viewRegister,
} from './register-engine.ts'
import type { Workspace } from './register-types.ts'
import { applyRelease, auditPayload, ReleaseError } from './release-engine.ts'
import type { ReleaseAction, SignedAudit } from './release-types.ts'

type Stage = { title: string; body: string; workspace: Workspace }

const clientName = 'Juniper Travel'
const plans = [
  { accountId: '1001001001', campaignId: '70101', name: 'Lisbon' },
  { accountId: '2002002002', campaignId: '70202', name: 'Kyoto' },
  { accountId: '3003003003', campaignId: '70303', name: 'Sedona' },
]
const csv = [
  'Account ID,Campaign ID,Campaign name,Currency,Lifetime budget',
  '1001001001,70101,Lisbon,USD,2000.00',
  '2002002002,70202,Kyoto,USD,2000.00',
  '3003003003,70303,Sedona,USD,2000.00',
].join('\r\n')
const requestId = () => randomBytes(16).toString('hex')

export function buildReleaseDrill(): Stage[] {
  const stages: Stage[] = []
  runDrill(clientName, stages)
  return stages
}

// The label travels with the signed download. Generate a fresh key for this
// example only, independent of any deployment credentials or real workspace.
export function buildSampleAudit(): SignedAudit {
  const state = runDrill(clientName + ' (fictional sample)')
  const payload = auditPayload(state, randomBytes(32).toString('hex'))
  const { publicKey, privateKey } = generateKeyPairSync('ed25519')
  return {
    payload,
    public_key: publicKey.export({ type: 'spki', format: 'der' }).subarray(-32).toString('hex'),
    signature: sign(null, Buffer.from(canonical(payload), 'utf8'), privateKey).toString('hex'),
  }
}

// Both examples run the same actions in memory. Only the walkthrough needs
// intermediate public views. Never export the private register or its links.
function runDrill(client: string, stages?: Stage[]) {
  const register = newRegister(client)
  const validThrough = new Date(Date.now() + 14 * 86_400_000).toISOString().slice(0, 10)
  // The register prepends campaigns. Keep the presentation in CSV order.
  for (const plan of plans.toReversed()) {
    const { campaign, token } = addCampaign(register, {
      ...plan,
      client,
      currency: 'USD',
      basis: 'lifetime',
      cents: 200_000,
      validThrough,
    })
    decide(register, campaign.id, token, {
      result: 'approved',
      by: 'Sample reviewer',
      note: 'Approved for the full campaign.',
    })
  }
  const digest = createHash('sha256').update(csv, 'utf8').digest('hex')
  const check = reconcile(register, parseBudgets(csv), digest)
  function apply(command: ReleaseAction) {
    const state = releaseInputs(register)
    applyRelease(state, command)
    register.book = state.book
  }
  function snapshot(title: string, body: string) {
    stages?.push({ title, body, workspace: viewRegister(register) })
  }

  apply({
    action: 'setLimit',
    requestId: requestId(),
    client,
    currency: 'USD',
    limitCents: 500_000,
  })
  snapshot(
    'Three matches, one shared limit',
    'Fictional client Juniper Travel approved $2,000 per campaign across three ad accounts. The export matches every approval, but $6,000 exceeds the client’s $5,000 limit.',
  )

  const [lisbon, kyoto, sedona] = register.campaigns.map(({ id }) => ({
    action: 'reserve' as const,
    requestId: requestId(),
    campaignId: id,
    checkId: check.id,
  }))
  apply(lisbon)
  apply(kyoto)
  snapshot(
    'Two buyers reserve $4,000',
    'The Lisbon and Kyoto teams each reserve $2,000. That leaves $1,000 available across all three accounts.',
  )

  apply({ action: 'dispatch', requestId: requestId(), reservationId: lisbon.requestId })
  try {
    apply(sedona)
    throw new Error('Sedona unexpectedly exceeded the shared limit.')
  } catch (error) {
    if (
      !(error instanceof ReleaseError) ||
      error.status !== 409 ||
      error.message !== 'This campaign exceeds the remaining lifetime budget.'
    )
      throw error
  }
  snapshot(
    'Sedona has to wait',
    'The buyer starts Lisbon manually but gets no confirmation. Its $2,000 still counts, so SantaShield declines Sedona’s $2,000 reservation.',
  )

  apply(lisbon)
  snapshot(
    'A retry changes nothing',
    'The buyer resends the original Lisbon reservation request. SantaShield recognizes it and keeps the same $1,000 available.',
  )

  apply({
    action: 'settle',
    requestId: requestId(),
    reservationId: lisbon.requestId,
    outcome: 'failed',
    reference: 'JT-418',
  })
  snapshot(
    'The buyer checks the platform',
    'The buyer finds that Lisbon failed to launch and records reference JT-418. This manual report frees $2,000, bringing the available budget to $3,000.',
  )

  apply(sedona)
  snapshot(
    'Sedona now fits',
    'The buyer retries Sedona and reserves $2,000. Kyoto and Sedona now hold $4,000 together. The team has $1,000 left and no confirmed launches.',
  )
  return releaseInputs(register)
}
