import type { Check, CheckRow } from './register-types'

// Quoting a CSV field only protects its boundaries. Spreadsheet applications
// can still evaluate a quoted formula or truncate an ID after the 15th digit.
// Keep the original, unmodified values in the JSON audit.
function text(value = '', forceText = false): string {
  if (!value) return ''
  const clean = value.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]+/gu, ' ')
  const first = clean.normalize('NFKC').trimStart()
  return forceText || /^[=+@\-'−]/u.test(first) ? "'" + clean : clean
}

function amount(cents?: number): string {
  if (cents === undefined) return ''
  if (!Number.isSafeInteger(cents)) throw new RangeError('Expected an exact number of cents.')
  const digits = Math.abs(cents).toString().padStart(3, '0')
  const decimal = (cents < 0 ? '-' : '') + digits.slice(0, -2) + '.' + digits.slice(-2)
  return digits.length > 15 ? "'" + decimal : decimal
}

function netChange({ plan, actual, reasons }: CheckRow): string {
  if (
    !plan ||
    !actual ||
    plan.accountId !== actual.accountId ||
    plan.campaignId !== actual.campaignId ||
    plan.basis !== actual.basis ||
    plan.currency !== actual.currency ||
    reasons.includes('Duplicate campaign in export') ||
    reasons.includes('Conflicting account currencies')
  )
    return ''
  return amount(actual.cents - plan.cents)
}

const utc = (value?: string) => (value ? new Date(value).toISOString() : '')
const columns: readonly [string, (row: CheckRow, check: Check) => string][] = [
  ['Result', (r) => (r.reasons.length ? 'Needs review' : 'Matched')],
  ['Reasons', (r) => text(r.reasons.join(' | '))],
  ['Client', (r) => text(r.plan?.client)],
  ['Plan campaign', (r) => text(r.plan?.name)],
  ['Export campaign', (r) => text(r.actual?.name)],
  ['Plan account ID', (r) => text(r.plan?.accountId, true)],
  ['Export account ID', (r) => text(r.actual?.accountId, true)],
  ['Plan campaign ID', (r) => text(r.plan?.campaignId, true)],
  ['Export campaign ID', (r) => text(r.actual?.campaignId, true)],
  ['Plan budget kind', (r) => text(r.plan?.basis)],
  ['Export budget kind', (r) => text(r.actual?.basis)],
  ['Plan currency', (r) => text(r.plan?.currency)],
  ['Export currency', (r) => text(r.actual?.currency)],
  ['Plan amount', (r) => amount(r.plan?.cents)],
  ['Export amount', (r) => amount(r.actual?.cents)],
  ['Net change (export minus plan)', netChange],
  ['Plan status', (r) => text(r.plan?.status)],
  ['Valid through (UTC)', (r) => text(r.plan?.validThrough)],
  ['Decision', (r) => text(r.plan?.decision?.result)],
  ['Reviewer (as entered)', (r) => text(r.plan?.decision?.by)],
  ['Decision note', (r) => text(r.plan?.decision?.note)],
  ['Decision at (UTC)', (r) => utc(r.plan?.decision?.at)],
  ['Revoked at (UTC)', (r) => utc(r.plan?.revokedAt)],
  ['Plan ID', (r) => text(r.plan?.id, true)],
  ['Plan created at (UTC)', (r) => utc(r.plan?.createdAt)],
  ['Link issued at (UTC)', (r) => utc(r.plan?.linkIssuedAt)],
  ['Link expires at (UTC)', (r) => utc(r.plan?.linkExpiresAt)],
  ['Check ID', (_, check) => text(check.id, true)],
  ['Checked at (UTC)', (_, check) => utc(check.at)],
  ['Source CSV SHA-256', (_, check) => text(check.digest, /^\d+(?:e\d+)?$/i.test(check.digest))],
]

function record(fields: string[]): string {
  return fields.map((field) => '"' + field.replaceAll('"', '""') + '"').join(',') + '\r\n'
}

/** Save as text/csv;charset=utf-8. Each row has its own currency and budget basis. */
export function checkCsv(check: Check): string {
  const header = record(columns.map(([name]) => name))
  return (
    '\uFEFF' +
    header +
    check.rows.map((row) => record(columns.map(([, value]) => value(row, check)))).join('')
  )
}

/** Exact typed check, without spreadsheet display transformations. */
export function proofJson(check: Check, workspaceName: string): string {
  return (
    JSON.stringify(
      {
        kind: 'budget-check',
        version: 1,
        workspaceName,
        source: {
          algorithm: 'SHA-256',
          digest: check.digest,
          scope: 'Original uploaded CSV bytes',
        },
        description:
          'Comparison snapshot. Amounts are integer cents. Reviewer names are self-reported. This file carries no digital signature or independent identity verification.',
        check,
      },
      null,
      2,
    ) + '\n'
  )
}
