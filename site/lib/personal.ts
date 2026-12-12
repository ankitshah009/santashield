export type Purchase = {
  supplier: string
  account: string
  quantity: number
  amountCents: number
  currency: string
  recurring: boolean
}

// The synthetic NP-042 approval in santashield/workshop.py is a one-time order.
export const approved: Readonly<Purchase> = Object.freeze({
  supplier: 'Evergreen Toys',
  account: 'NP-1225',
  quantity: 100,
  amountCents: 50_000,
  currency: 'USD',
  recurring: false,
})

const fields = Object.keys(approved) as (keyof Purchase)[]

function valid(field: keyof Purchase, value: unknown): boolean {
  switch (field) {
    case 'supplier':
    case 'account':
      return typeof value === 'string' && value.trim() !== '' && !/[\p{Cc}\p{Cs}]/u.test(value)
    case 'quantity':
    case 'amountCents':
      return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
    case 'currency':
      return typeof value === 'string' && /^[A-Z]{3}$/.test(value)
    case 'recurring':
      return typeof value === 'boolean'
  }
}

export function comparePurchase(actual: Purchase): (keyof Purchase)[] {
  if (
    !actual ||
    typeof actual !== 'object' ||
    Array.isArray(actual) ||
    Reflect.ownKeys(actual).length !== fields.length
  ) {
    throw new TypeError('Invalid checkout details.')
  }

  return fields.filter((field) => {
    // Never invoke a getter or accept a value inherited from a prototype.
    const entry = Object.getOwnPropertyDescriptor(actual, field)
    if (!entry?.enumerable || !('value' in entry) || !valid(field, entry.value)) {
      throw new TypeError(`Invalid checkout field: ${field}.`)
    }
    return entry.value !== approved[field]
  })
}
