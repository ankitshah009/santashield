import type { ReleaseAction, ReleaseView, SignedAudit } from './release-types'
import type { BudgetRow } from './budget-import'

export type { BudgetRow }
export { budgetCurrencies as currencies } from './budget-import'
export type Plan = BudgetRow & {
  client: string
  validThrough: string // YYYY-MM-DD inclusive UTC
}
export type Decision = {
  result: 'approved' | 'declined'
  by: string
  note: string
  at: string // all timestamps ISO UTC
}
export type Campaign = Plan & {
  id: string
  status: 'pending' | 'approved' | 'declined' | 'revoked' | 'expired'
  createdAt: string
  linkExpiresAt: string
  decision?: Decision
  revokedAt?: string
  linkIssuedAt: string
}
export type Approval = { workspace: string; campaign: Campaign }
export type CheckRow = {
  plan: Campaign | null
  actual: BudgetRow | null
  reasons: string[] // [] means matched
}
export type Check = {
  id: string
  at: string
  digest: string // sha256 raw uploaded bytes
  rows: CheckRow[]
}
export type Workspace = {
  name: string
  campaigns: Campaign[]
  checks: Check[]
  releases?: ReleaseView
}
export type Guest = { workspaceId: string; id: string; token: string }
export type Action =
  | ReleaseAction
  | { action: 'audit' }
  | { action: 'create'; name: string }
  | { action: 'login' | 'erase'; code: string }
  | { action: 'load' | 'logout' }
  | { action: 'add'; plan: Plan }
  | { action: 'revoke' | 'reissue'; id: string }
  | { action: 'compare'; csv: string; accountId?: string; currency?: string }
  | ({ action: 'preview' } & Guest)
  | ({ action: 'decide'; decision: Omit<Decision, 'at'> } & Guest)
export type Reply = {
  workspaceId?: string
  workspace?: Workspace
  code?: string
  guest?: Guest
  approval?: Approval
  error?: string
  audit?: SignedAudit
}
