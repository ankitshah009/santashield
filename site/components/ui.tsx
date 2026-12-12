import type { Campaign, CampaignEvent, Field } from './types'
import { reviewRequest } from '../lib/browser-session'

export function Icon({ name }: { name: string }) {
  return (
    <svg className="icon" aria-hidden="true">
      <use href={'/static/icons.svg#' + name} />
    </svg>
  )
}
export const fields: Record<Field, string> = {
  budget_cents: 'Budget',
  copy: 'Ad copy',
  destination: 'Landing page',
  creative_sha256: 'Creative SHA-256',
  ad_account: 'Ad account',
  platform: 'Platform',
  market: 'Market',
  currency: 'Currency',
  evaluation_id: 'Evaluation ID',
}
export const names: Record<CampaignEvent['action'], string> = {
  start: 'First publisher check',
  edit: 'Publisher edit checked',
  restore: 'Approved ad restored',
  activate: 'Sandbox activated',
  drift: 'Outside edit detected',
}
export function money(cents: number) {
  return (cents / 100).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: cents % 100 ? 2 : 0,
  })
}
export function fmt(key: Field, value: number | string) {
  return key === 'budget_cents' ? money(Number(value)) : String(value)
}
export function stamp(value: string) {
  return new Date(value).toLocaleTimeString('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
  })
}
export function summary(state: Campaign) {
  const delta = state.current.budget_cents - state.approved.budget_cents
  if (!state.signature_valid) return 'The approval signature could not be verified.'
  if (delta > 0) return money(delta) + ' over the signed budget.'
  if (delta < 0) return money(-delta) + ' below the signed budget.'
  if (state.changes.length)
    return (
      state.changes.map((change) => fields[change.field]).join(', ') + ' changed since approval.'
    )
  return state.status === 'active'
    ? 'Monitoring for publisher changes.'
    : 'All nine fields match the signed approval.'
}
const originals = new WeakMap<object, string>()
export class RequestError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message)
  }
}
export async function post<T>(route: string, body: object, signal?: AbortSignal): Promise<T> {
  const response = await reviewRequest(route, body, signal)
  const raw = await response.text()
  let data
  try {
    data = JSON.parse(raw)
  } catch {
    throw new RequestError('The review service did not respond. Try again.', response.status)
  }
  if (!response.ok)
    throw new RequestError(
      typeof data?.detail === 'string' ? data.detail : 'Unable to complete the request.',
      response.status,
    )
  if (data && typeof data === 'object') originals.set(data, raw)
  return data
}
export function download(value: object, filename: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    new Blob([originals.get(value) ?? JSON.stringify(value)], { type: 'application/json' }),
  )
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 10000)
}
