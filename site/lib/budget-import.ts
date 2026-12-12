// Campaign-level exports in major currency units. The same parser runs in
// browsers and on the server without credentials, locale or mutable state.
export type BudgetRow = {
  accountId: string
  campaignId: string
  name: string
  currency: string
  basis: 'daily' | 'lifetime'
  cents: number
}
export const budgetCurrencies = [
  'USD',
  'GBP',
  'EUR',
  'CAD',
  'AUD',
  'INR',
  'SGD',
  'NZD',
  'CHF',
  'BRL',
  'MXN',
  'HKD',
  'ZAR',
  'SEK',
  'NOK',
  'DKK',
  'PLN',
  'AED',
] as const

export const budgetTemplate =
  'Account ID,Campaign ID,Campaign name,Currency,Budget type,Budget\r\n' +
  '1234567890,9876543210,Holiday collection,USD,lifetime,5000.00\r\n'

export class BudgetImportError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'BudgetImportError'
  }
}

function fail(message: string): never {
  throw new BudgetImportError(message)
}

function required(value: unknown, label: string): string {
  if (typeof value !== 'string' || !value.trim()) fail('Enter a ' + label + '.')
  return value.trim()
}

// These fields are opaque strings. A spreadsheet can silently round an ad ID
// before saving, so never try to reconstruct IDs from scientific notation.
function id(value: string, account: boolean) {
  let result = typeof value === 'string' ? value.trim() : ''
  if (result.startsWith("'")) result = result.slice(1)
  if (account) {
    result = result.replace(/^act_/i, '')
    if (/^\d{3}-\d{3}-\d{4}$/.test(result)) result = result.replaceAll('-', '')
  }
  if (!/^\d{1,40}$/.test(result) || /^0+$/.test(result)) {
    fail(
      'Use a valid ' +
        (account ? 'account' : 'campaign') +
        ' ID with up to 40 digits. Export IDs as text to avoid rounding.',
    )
  }
  return result
}

export const normalizeAccountId = (value: string) => id(value, true)
export const normalizeCampaignId = (value: string) => id(value, false)

function currencyCode(value: string) {
  const currency = typeof value === 'string' ? value.trim() : ''
  if (
    !/^[a-z]{3}$/i.test(currency) ||
    !budgetCurrencies.some((code) => code === currency.toUpperCase())
  )
    fail('Use a supported currency code such as USD, EUR or GBP.')
  return currency.toUpperCase()
}

function displayName(value: string) {
  const name = required(value, 'campaign name')
  if (/[\p{C}\p{Zl}\p{Zp}]/u.test(value) || [...name].length > 200)
    fail('Use a campaign name with 1 to 200 printable characters on one line.')
  if (/^[=+@-]/.test(name.normalize('NFKC').trimStart()))
    fail('Remove the spreadsheet formula prefix from the campaign name.')
  return name
}

export function cleanBudgetRow(row: BudgetRow): BudgetRow {
  if (!row || typeof row !== 'object' || Array.isArray(row)) fail('Enter a campaign budget.')
  const { basis, cents } = row
  if (basis !== 'daily' && basis !== 'lifetime')
    fail('Choose daily or lifetime for the budget type.')
  if (!Number.isSafeInteger(cents) || cents <= 0) fail('Enter a positive budget in whole cents.')
  return {
    accountId: normalizeAccountId(row.accountId),
    campaignId: normalizeCampaignId(row.campaignId),
    name: displayName(row.name),
    currency: currencyCode(row.currency),
    basis,
    cents,
  }
}

const maximumBytes = 512 * 1024
type RecordLine = { line: number; fields: string[] }

function delimiter(text: string) {
  const found = new Set<string>()
  let quoted = false
  for (const c of text) {
    if (c === '"') quoted = !quoted
    if (quoted) continue
    if (c === '\n') break
    if (c === ',' || c === '\t' || c === ';') found.add(c)
  }
  if (found.size !== 1) fail('Use a single comma, tab or semicolon separator and a header row.')
  return [...found][0]
}

// RFC-style quoting with physical line numbers. Read the whole file or reject
// it: silently dropping a malformed row could hide the only over-budget ad.
function records(input: string) {
  if (typeof input !== 'string') fail('Choose a UTF-8 campaign CSV file.')
  if (input.length > maximumBytes || new TextEncoder().encode(input).length > maximumBytes)
    fail('Split the export into files of at most 512 KiB each.')
  if (!input.trim()) fail('Choose a nonempty campaign CSV file.')
  if (/[\u0000\ufffd\ud800-\udfff]/u.test(input))
    fail('Save the export as UTF-8 CSV or tab-delimited text.')
  let text = input.replace(/^\ufeff/, '').replace(/\r\n?/g, '\n')
  const preamble = /^(?:[ ]*\n)*(?:sep=([,\t;])\n)?/i.exec(text)!
  text = text.slice(preamble[0].length)
  const sep = preamble[1] ?? delimiter(text)
  let line = 1 + (preamble[0].match(/\n/g)?.length ?? 0)
  let index = 0
  const result: RecordLine[] = []
  while (index < text.length) {
    const firstLine = line
    const fields: string[] = []
    while (true) {
      let value = ''
      if (text[index] === '"') {
        index++
        while (true) {
          if (index >= text.length) fail('Line ' + firstLine + ' has an unclosed quoted field.')
          const c = text[index++]
          if (c === '"') {
            if (text[index] !== '"') break
            index++
          }
          if (c === '\n') line++
          value += c
        }
        while (text[index] === ' ') index++
        if (index < text.length && text[index] !== sep && text[index] !== '\n')
          fail('Line ' + line + ' has text after a closing quote.')
      } else {
        const start = index
        while (index < text.length && text[index] !== sep && text[index] !== '\n') {
          if (text[index] === '"')
            fail(
              'Line ' +
                line +
                ' has a misplaced quote. Quote the full field and double inner quotes.',
            )
          index++
        }
        value = text.slice(start, index)
      }
      fields.push(value)
      if (fields.length > 512) fail('Export only campaign columns. The maximum is 512 columns.')
      if (text[index] !== sep) break
      index++
    }
    if (text[index] === '\n') {
      index++
      line++
    }
    if (fields.length === 1 && !fields[0].trim()) continue
    if (result.length && fields.length !== result[0].fields.length)
      fail(
        'Line ' +
          firstLine +
          ' has a different number of fields than the header. Quote names and amounts containing separators.',
      )
    result.push({ line: firstLine, fields })
    if (result.length > 201)
      fail('Split the export into files with at most 200 campaign rows each.')
  }
  if (result.length < 2) fail('Include a header and at least one campaign row.')
  return result
}

const aliases = {
  accountId: [
    'accountid',
    'adaccountid',
    'customerid',
    'customeraccountid',
    'googleadscustomerid',
    'clientcustomerid',
  ],
  campaignId: ['campaignid'],
  name: ['campaign', 'campaignname'],
  currency: [
    'currency',
    'currencycode',
    'accountcurrency',
    'accountcurrencycode',
    'adaccountcurrency',
    'campaigncurrency',
  ],
  daily: ['dailybudget', 'campaigndailybudget', 'averagedailybudget', 'campaignaveragedailybudget'],
  lifetime: [
    'lifetimebudget',
    'campaignlifetimebudget',
    'campaigntotalbudget',
    'totalcampaignbudget',
    'totalbudget',
  ],
  amount: ['budget', 'campaignbudget', 'budgetamount', 'campaignbudgetamount'],
  basis: [
    'budgettype',
    'campaignbudgettype',
    'budgetperiod',
    'campaignbudgetperiod',
    'budgetbasis',
    'campaignbudgetbasis',
  ],
} as const

type Field = keyof typeof aliases
type Columns = Partial<Record<Field, number>>
const titles: Record<Field, string> = {
  accountId: 'Account ID',
  campaignId: 'Campaign ID',
  name: 'Campaign name',
  currency: 'Currency',
  basis: 'Budget type',
  daily: 'Daily budget',
  lifetime: 'Lifetime budget',
  amount: 'Budget',
}
const labels = new Map<string, Field>()
for (const field of Object.keys(aliases) as Field[])
  for (const label of aliases[field]) labels.set(label, field)
const normalized = (value: string) => value.toLowerCase().replace(/[\s_-]+/g, '')
const amounts = ['daily', 'lifetime', 'amount'] as const

function layout(header: string[]) {
  const columns: Columns = {}
  let customer = false
  const units = new Map<number, string>()
  const lowerLevel: number[] = []
  const shared: number[] = []
  for (const [index, label] of header.entries()) {
    const raw = label.trim()
    const suffix = /\(([a-z]{3})\)$/i.exec(raw)
    const key = normalized(suffix ? raw.slice(0, suffix.index) : raw)
    if (/^(?:adset|adgroup|ad)(?:id|name)$/.test(key) || key === 'adgroup' || key === 'adset')
      lowerLevel.push(index)
    if (['sharedbudget', 'sharedbudgetid', 'sharedbudgetname', 'issharedbudget'].includes(key))
      shared.push(index)
    const field = labels.get(key)
    if (!field) continue
    if (columns[field] !== undefined)
      fail(
        'Two columns describe the same campaign field. Keep only one ' + titles[field] + ' column.',
      )
    columns[field] = index
    if (field === 'accountId' && key.endsWith('customerid')) customer = true
    if (suffix && (field === 'daily' || field === 'lifetime' || field === 'amount'))
      units.set(index, currencyCode(suffix[1]))
  }
  if (columns.campaignId === undefined)
    fail('Include Campaign ID. A campaign name alone cannot identify a budget.')
  if (columns.name === undefined) fail('Include Campaign name or Campaign in the export.')
  if (amounts.every((field) => columns[field] === undefined))
    fail('Include a campaign budget. Spend, ad set budgets and shared limits cannot replace it.')
  return { columns, customer, units, lowerLevel, shared }
}

function period(value: string): BudgetRow['basis'] {
  const key = normalized(value)
  if (['daily', 'dailybudget', 'averagedaily', 'averagedailybudget', 'day', 'perday'].includes(key))
    return 'daily'
  if (
    [
      'lifetime',
      'lifetimebudget',
      'total',
      'totalbudget',
      'campaigntotal',
      'campaigntotalbudget',
    ].includes(key)
  )
    return 'lifetime'
  fail('Set Budget type to daily or lifetime. Shared and ad set budgets are unsupported.')
}

const symbols: Record<string, string[]> = {
  $: ['USD', 'CAD', 'AUD', 'SGD', 'NZD', 'MXN', 'HKD'],
  '€': ['EUR'],
  '£': ['GBP'],
  '₹': ['INR'],
  R$: ['BRL'],
}

function money(raw: string, currency: string) {
  let value = raw.trim()
  if (value.length > 64) fail('Enter a short decimal amount in account currency.')
  const code = /^([a-z]{3})\s+|\s+([a-z]{3})$/i.exec(value)
  const symbol = /^(R\$|[$€£₹])/.exec(value)?.[0]
  if (code) {
    if (currencyCode(code[1] ?? code[2]) !== currency)
      fail('The amount and currency code disagree.')
    value = value.replace(code[0], '').trim()
  } else if (symbol) {
    if (!symbols[symbol].includes(currency)) fail('The budget symbol and currency code disagree.')
    value = value.slice(symbol.length).trim()
  }
  // Decimal point, or decimal comma when unambiguous. A comma followed by
  // three digits is the English thousands separator on grouped amounts.
  if (/^\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?$/.test(value)) value = value.replaceAll(',', '')
  else if (/^(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}$/.test(value))
    value = value.replaceAll('.', '').replace(',', '.')
  if (!/^\d+(?:\.\d{1,2})?$/.test(value))
    fail(
      'Enter a campaign budget such as 5000.00 with at most two decimal places in account currency.',
    )
  const [whole, fraction = ''] = value.split('.')
  const cents = Number(whole + fraction.padEnd(2, '0'))
  if (!Number.isSafeInteger(cents) || cents <= 0)
    fail('Use a positive campaign budget within the safe cent range.')
  return cents
}

type Defaults = { accountId?: string; currency?: string }

export function parseBudgets(text: string, defaults: Defaults = {}): BudgetRow[] {
  const [header, ...data] = records(text)
  const { columns, customer, units, lowerLevel, shared } = layout(header.fields)
  if (
    columns.accountId === undefined &&
    (typeof defaults?.accountId !== 'string' || !defaults.accountId.trim())
  )
    fail('Include Account ID or supply the missing account ID for this file.')
  if (
    columns.currency === undefined &&
    (typeof defaults?.currency !== 'string' || !defaults.currency.trim())
  )
    fail('Include Currency or supply the missing currency for this file.')
  const seen = new Map<string, number>()
  const currencies = new Map<string, string>()
  return data.map(({ line, fields }) => {
    try {
      const get = (field: Field) => (columns[field] === undefined ? '' : fields[columns[field]])
      if (lowerLevel.some((i) => fields[i].trim()))
        fail('Export campaign rows only. Remove the ad, ad set or ad group breakdown.')
      if (shared.some((i) => !/^(?:no|false|0)?$/i.test(fields[i].trim())))
        fail('Shared budgets cannot be checked as a single campaign. Export individual budgets.')
      const accountId = normalizeAccountId(
        columns.accountId === undefined ? defaults.accountId! : get('accountId'),
      )
      const campaignId = normalizeCampaignId(get('campaignId'))
      const currency = currencyCode(
        columns.currency === undefined ? defaults.currency! : get('currency'),
      )
      const filled = amounts.filter((field) => get(field).trim())
      if (filled.length !== 1)
        fail('Provide exactly one daily or lifetime amount per campaign row.')
      const field = filled[0]
      const unit = units.get(columns[field]!)
      if (unit && unit !== currency) fail('The budget column and account currency disagree.')
      const explicit = get('basis').trim() ? period(get('basis')) : undefined
      // Google Ads Editor documents Budget as a campaign daily budget alias.
      // A generic Budget without a Google customer column needs its own period.
      const basis =
        field === 'amount'
          ? (explicit ?? (customer && columns.basis === undefined ? 'daily' : undefined))
          : field
      if (!basis)
        fail(
          'Include Budget type (daily or lifetime) or label the budget column Daily budget or Lifetime budget.',
        )
      if (explicit && explicit !== basis) fail('The budget column and Budget type disagree.')
      const row = cleanBudgetRow({
        accountId,
        campaignId,
        name: get('name'),
        currency,
        basis,
        cents: money(get(field), currency),
      })
      const key = row.accountId + ':' + row.campaignId
      const prior = seen.get(key)
      if (prior)
        fail(
          'This account and campaign already appear on line ' +
            prior +
            '. Export one row per campaign.',
        )
      if (currencies.has(row.accountId) && currencies.get(row.accountId) !== row.currency)
        fail('Use one currency per account. Check the account ID and currency.')
      seen.set(key, line)
      currencies.set(row.accountId, row.currency)
      return row
    } catch (error) {
      if (error instanceof BudgetImportError) fail('Line ' + line + '. ' + error.message)
      throw error
    }
  })
}
