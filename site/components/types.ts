export type Config = {
  hosted?: boolean
  vault_status: 'disabled' | 'unavailable' | 'needs_unlock' | 'configured'
  approval_key: string
  witness_key: string
  audit_key: string
  grok: boolean
  sealing: boolean
}
export type Edits = Partial<
  Pick<Ad, 'budget_cents' | 'market' | 'ad_account' | 'destination' | 'copy'>
>
export type Ad = {
  budget_cents: number
  copy: string
  destination: string
  creative_sha256: string
  copy_sha256: string
  ad_account: string
  platform: string
  market: string
  currency: string
  evaluation_id: string
}
export type Field = Exclude<keyof Ad, 'copy_sha256'>
export type Change = { field: Field; approved: string | number; current: string | number }
export type Status = 'paused' | 'ready' | 'active'
export type CampaignEvent = {
  revision: number
  action: 'start' | 'edit' | 'activate' | 'drift' | 'restore'
  status: Status
  changed_fields: Field[]
  detail: string
  changes: Change[]
  at: string
}
export type Manifest = {
  payload: Omit<Ad, 'copy'> & { signed_at: string; kind: string; verdict: string }
  signature: string
  public_key: string
}
export type Campaign = {
  activation?: { public_key: string; signature: string; payload: Record<string, unknown> } | null
  session_id: string
  publisher_id: string
  revision: number
  status: Status
  matched: boolean
  signature_valid: boolean
  manifest: Manifest
  approved: Ad
  current: Ad
  changes: Change[]
  events: CampaignEvent[]
}
