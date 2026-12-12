import { createHash } from 'node:crypto'
import { budgetTemplate, parseBudgets } from './budget-import.ts'
import { approved, comparePurchase, type Purchase } from './personal.ts'
import { addCampaign, decide, newRegister, reconcile } from './register-engine.ts'

const giftCases = ['payee', 'monthly', 'extra_zero', 'original'] as const
const budgetCases = ['overrun', 'original'] as const

function definition(
  name: string,
  title: string,
  description: string,
  scenarios: readonly string[],
) {
  return {
    name,
    title,
    description,
    inputSchema: {
      type: 'object',
      properties: { scenario: { type: 'string', enum: [...scenarios] } },
      required: ['scenario'],
      additionalProperties: false,
    },
    annotations: {
      readOnlyHint: true,
      destructiveHint: false,
      idempotentHint: true,
      openWorldHint: false,
    },
  }
}

export const tools = [
  definition(
    'check_gift_order',
    'Check a fictional gift order',
    'Compare synthetic order NP-042 with a changed payee, monthly charge, extra zero or original checkout. No order or payment is sent.',
    giftCases,
  ),
  definition(
    'check_campaign_budget',
    'Check a fictional campaign budget',
    'Compare a synthetic campaign export with a $5,000 lifetime approval. Try a $50,000 proposal or the original amount. No ad account is accessed.',
    budgetCases,
  ),
]

// Only a scenario ID can cross the tool boundary. Never accept user records,
// credentials, a caller-supplied approval or instructions to execute an action.
function scenario<T extends string>(args: unknown, allowed: readonly T[]): T {
  if (
    args &&
    typeof args === 'object' &&
    !Array.isArray(args) &&
    (Object.getPrototypeOf(args) === Object.prototype || Object.getPrototypeOf(args) === null) &&
    Reflect.ownKeys(args).length === 1
  ) {
    const field = Object.getOwnPropertyDescriptor(args, 'scenario')
    if (field?.enumerable && 'value' in field) {
      const choice = allowed.find((id) => id === field.value)
      if (choice) return choice
    }
  }
  throw new TypeError('Choose one of the listed scenarios and supply no other fields.')
}

const usd = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 0,
})
const dollars = (cents: number) => usd.format(cents / 100)
type Difference = { field: string; approved: string; proposed: string }

function result(reference: string, scenario: string, differences: Difference[], summary: string) {
  return {
    decision: differences.length ? 'BLOCKED' : 'MATCH',
    reference,
    scenario,
    differences,
    summary: 'Synthetic example. ' + summary,
    synthetic: true,
    executed: false,
  }
}

const labels: Record<keyof Purchase, string> = {
  supplier: 'Seller',
  account: 'Payee account',
  quantity: 'Quantity',
  amountCents: 'Order total',
  currency: 'Currency',
  recurring: 'Billing',
}

function display(order: Purchase, key: keyof Purchase) {
  if (key === 'amountCents') return dollars(order.amountCents)
  if (key === 'recurring') return order.recurring ? 'Monthly' : 'One-time'
  return String(order[key])
}

function giftOrder(id: (typeof giftCases)[number]) {
  const changes = {
    payee: { account: 'NP-1226' },
    monthly: { recurring: true },
    extra_zero: { amountCents: approved.amountCents * 10 },
    original: {},
  }
  const checkout = { ...approved, ...changes[id] }
  const differences = comparePurchase(checkout).map((key) => ({
    field: labels[key],
    approved: display(approved, key),
    proposed: display(checkout, key),
  }))
  const change = differences[0]
  const finding = change
    ? change.field + ' changed from ' + change.approved + ' to ' + change.proposed + '.'
    : 'All six checkout fields match the approved order.'
  return result('NP-042', id, differences, finding + ' No order or payment was sent.')
}

function campaignBudget(id: (typeof budgetCases)[number]) {
  // Reuse the workspace parser and decision engine in a disposable register.
  const [plan] = parseBudgets(budgetTemplate)
  const register = newRegister('Synthetic example')
  const { campaign, token } = addCampaign(register, {
    ...plan,
    client: 'Evergreen Toys',
    validThrough: new Date(Date.now() + 86_400_000).toISOString().slice(0, 10),
  })
  decide(register, campaign.id, token, { result: 'approved', by: 'Sample reviewer', note: '' })
  const csv =
    id === 'original'
      ? budgetTemplate
      : 'Account ID,Campaign ID,Campaign name,Currency,Lifetime budget\r\n' +
        '1234567890,9876543210,Holiday collection,USD,50000.00\r\n'
  const digest = createHash('sha256').update(csv, 'utf8').digest('hex')
  const { rows } = reconcile(register, parseBudgets(csv), digest)
  const { actual, reasons } = rows[0]
  if (rows.length !== 1 || !actual || reasons.some((reason) => reason !== 'Above budget')) {
    throw new Error('The campaign example could not be compared.')
  }
  const differences = reasons.map(() => ({
    field: 'Lifetime budget',
    approved: dollars(plan.cents),
    proposed: dollars(actual.cents),
  }))
  const finding = differences.length
    ? `The ${dollars(actual.cents)} proposal exceeds the approved ${dollars(plan.cents)} lifetime budget by ${dollars(actual.cents - plan.cents)}.`
    : 'The ' + dollars(plan.cents) + ' lifetime budget matches the approval.'
  return result(plan.campaignId, id, differences, finding + ' No ad was changed or launched.')
}

export function callTool(name: string, args: unknown): Record<string, unknown> {
  switch (name) {
    case 'check_gift_order':
      return giftOrder(scenario(args, giftCases))
    case 'check_campaign_budget':
      return campaignBudget(scenario(args, budgetCases))
    default:
      throw new TypeError('Unknown tool.')
  }
}
