/** All amounts are integer minor units. Timestamps are UTC ISO-8601 strings. */
export type ReleasePolicy = { client: string; currency: string; limitCents: number }
export type ReleaseAction =
  | ({ action: 'setLimit'; requestId: string } & ReleasePolicy)
  | { action: 'reserve'; requestId: string; campaignId: string; checkId: string }
  | { action: 'dispatch' | 'cancel'; requestId: string; reservationId: string }
  | {
      action: 'settle'
      requestId: string
      reservationId: string
      outcome: 'confirmed' | 'failed'
      reference: string
    }
export type Reservation = {
  id: string
  campaignId: string
  checkId: string
  accountId: string
  platformCampaignId: string
  name: string
  cents: number
  reservedAt: string
  expiresAt: string
  status: 'reserved' | 'expired' | 'cancelled' | 'uncertain' | 'confirmed' | 'failed'
  dispatchedAt?: string
  resolvedAt?: string
  reference?: string
}
export type ReleaseView = {
  policy: ReleasePolicy
  reservedCents: number
  uncertainCents: number
  confirmedCents: number
  remainingCents: number
  reservations: Reservation[]
  eligible: string[] // register campaign ids, including otherwise eligible plans over remaining capacity
  blocked: Record<string, string> // register campaign id -> displayable reason
  tip: string
  eventCount: number
}
export type SignedAudit = {
  public_key: string
  signature: string
  payload: Record<string, unknown>
}
