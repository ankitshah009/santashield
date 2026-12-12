import assert from 'node:assert/strict'
import { availableParallelism } from 'node:os'
import { describe, it } from 'node:test'
import {
  BudgetImportError,
  budgetCurrencies,
  budgetTemplate,
  cleanBudgetRow,
  normalizeAccountId,
  normalizeCampaignId,
  parseBudgets,
} from '../lib/budget-import.ts'

const sample = {
  accountId: '1234567890',
  campaignId: '9876543210',
  name: 'Holiday collection',
  currency: 'USD',
  basis: 'lifetime',
  cents: 500000,
}
const head = 'Account ID,Campaign ID,Campaign name,Currency,Budget type,Budget'
const record = '1234567890,9876543210,Holiday collection,USD,lifetime,5000.00'
const example = (amount) => head + '\n1,2,Holiday,USD,daily,"' + amount + '"'
const one = (text, defaults) => {
  const rows = parseBudgets(text, defaults)
  assert.equal(rows.length, 1)
  return rows[0]
}
function rejects(text, message, defaults) {
  assert.throws(
    () => parseBudgets(text, defaults),
    (err) => err instanceof BudgetImportError && message.test(err.message),
  )
}

describe('Campaign-level budget imports', { concurrency: availableParallelism() }, () => {
  it('ships one Excel-friendly sample row and round-trips the complete plan', () => {
    assert.equal(budgetTemplate, head + '\r\n' + record + '\r\n')
    assert.deepEqual(one(budgetTemplate), sample)
    assert.deepEqual(cleanBudgetRow({ ...sample, extra: 'ignore' }), sample)
  })
  it('does not convert long or zero-padded IDs through a number', () => {
    const long = '0001234567890123456789012345678901234567'
    assert.equal(normalizeCampaignId(long), long)
    assert.equal(normalizeAccountId('act_' + long), long)
    assert.equal(one(head + '\n1,' + long + ',Sale,CAD,daily,100.01').campaignId, long)
  })
  it('accepts Google Ads Editor aliases with hyphenated customer numbers, BOM and tab separators', () => {
    const header =
      'Customer ID\tCampaign ID\tCampaign\tCurrency code\tCampaign daily budget\tStatus'
    const data = '123-456-7890\t9876543210\tHoliday collection\tusd\t$5,000.00\tEnabled'
    for (const alias of ['Daily budget', 'campaign_daily_budget', 'BUDGET', 'CampaignBudget']) {
      const file = '\ufeff' + header.replace('Campaign daily budget', alias) + '\r\n' + data
      assert.deepEqual(one(file), { ...sample, basis: 'daily' })
    }
  })
  it('accepts Meta campaign budget columns, optional blank counterpart, and exact ID text', () => {
    const file = [
      'Campaign Name,Campaign ID,Ad account ID,Campaign Daily Budget,Campaign Lifetime Budget,Account Currency',
      '"Gifts, ""under 50"" ✨",1234567890123456789,act_22,0.29,,CAD',
      'Retargeting,1234567890123456790,act_22,,"1,200.85",CAD',
    ].join('\n')
    assert.deepEqual(parseBudgets(file), [
      {
        accountId: '22',
        campaignId: '1234567890123456789',
        name: 'Gifts, "under 50" ✨',
        currency: 'CAD',
        basis: 'daily',
        cents: 29,
      },
      {
        accountId: '22',
        campaignId: '1234567890123456790',
        name: 'Retargeting',
        currency: 'CAD',
        basis: 'lifetime',
        cents: 120085,
      },
    ])
  })
  it('recognizes a single amount and an explicit budget type, with unrelated columns', () => {
    const text =
      'Campaign,Campaign Budget Type,Notes,Campaign_Budget,Campaign_ID,Customer_ID,Currency_Code\n' +
      'Winter,Campaign total,"one\n""two""",USD 123.4,\'456,123,USD'
    assert.deepEqual(one(text), {
      accountId: '123',
      campaignId: '456',
      name: 'Winter',
      currency: 'USD',
      basis: 'lifetime',
      cents: 12340,
    })
  })
  it('uses supplied account and currency only for missing columns', () => {
    const file = 'Campaign name,Campaign ID,Lifetime budget\nHoliday collection,9876543210,5000'
    const defaults = { accountId: sample.accountId, currency: 'usd' }
    rejects(file, /Account ID/)
    rejects(file, /Currency/, { accountId: sample.accountId })
    rejects(file, /Account ID/, { accountId: 999, currency: 'USD' })
    assert.deepEqual(one(file, defaults), sample)
    assert.deepEqual(one(budgetTemplate, { accountId: '100', currency: 'EUR' }), sample)
    rejects(budgetTemplate.replace('1234567890', ''), /account ID/, defaults)
    rejects(budgetTemplate.replace(',USD,', ',,'), /currency/i, defaults)
  })
  it('makes cents from strings without binary floating point or rounding', () => {
    for (const [decimal, expected] of [
      ['0.01', 1],
      ['0.29', 29],
      ['1.1', 110],
      ['1,200', 120000],
      ['1,200.01', 120001],
      ['USD 2.03', 203],
      ['2.03 USD', 203],
      ['$5,000.00', 500000],
      ['90071992547409.91', Number.MAX_SAFE_INTEGER],
    ])
      assert.equal(one(example(decimal)).cents, expected)
    for (const amount of [
      '0',
      '0.00',
      '-1',
      '+1',
      '(10)',
      '1e3',
      '0.009',
      '1.005',
      'NaN',
      '1 2',
      '1,23,456',
      'USD 1 EUR',
      '90071992547409.92',
    ]) {
      rejects(example(amount), /Line 2/)
    }
  })
  it('reads semicolon and decimal-comma exports with Excel separator hints', () => {
    const file =
      '\ufeffsep=;\r\n' + head.replaceAll(',', ';') + '\r1;2;Décembre;EUR;lifetime;€1.234,56\r'
    assert.equal(one(file).cents, 123456)
    assert.equal(one(file.replace('1.234,56', '12,7')).cents, 1270)
  })
  it('validates the currency column, amount and label together', () => {
    for (const code of budgetCurrencies) {
      assert.equal(
        one(budgetTemplate.replace(',USD,', ',' + code.toLowerCase() + ',')).currency,
        code,
      )
    }
    rejects(example('€50'), /currency/)
    rejects(example('EUR 50'), /currency/)
    rejects(example('50').replace('Budget type,Budget', 'Budget type,Budget (CAD)'), /currency/)
    for (const code of ['US', 'ZZZ', 'JPY', 'KWD', 'USD$'])
      rejects(budgetTemplate.replace('USD', code), /currency/)
  })
  it('never adds daily budgets to lifetime budgets or infers a period from spend', () => {
    const prefix = 'Account ID,Campaign ID,Campaign,Currency,'
    const row = '\n1,2,Holiday,USD,'
    rejects(prefix + 'Budget' + row + '1', /Budget type/)
    rejects(prefix + 'Amount spent' + row + '100', /campaign budget/)
    rejects(prefix + 'Ad set daily budget' + row + '100', /campaign budget/)
    rejects(prefix + 'Budget,Budget type' + row + '100,shared', /Budget type/)
    rejects(prefix + 'Campaign daily budget,Budget type' + row + '100,lifetime', /disagree/)
    rejects(prefix + 'Daily budget,Lifetime budget' + row + '10,100', /exactly one/)
    rejects(prefix + 'Daily budget,Lifetime budget' + row + ',', /exactly one/)
    rejects(prefix + 'Daily budget,Shared budget' + row + '10,Yes', /Shared/)
    rejects(prefix + 'Budget,Budget type' + row + 'Using ad set budget,daily', /campaign budget/)
    rejects(prefix + 'Campaign daily budget,Ad set ID' + row + '10,1234', /campaign rows/)
  })
  it('rejects ambiguous headers and duplicate scoped records while permitting IDs in another account', () => {
    rejects(head + ',Customer ID\n' + record + ',22', /same campaign field/)
    rejects(head + ',Campaign_ID\n' + record + ',9876543210', /same campaign field/)
    rejects(head.replace('Campaign ID', 'Name') + '\n' + record, /Campaign ID/)
    rejects(head.replace('Campaign name', 'Label') + '\n' + record, /Campaign name/)
    rejects(budgetTemplate + record, /Line 3.*line 2/)
    rejects(budgetTemplate + record.replace('1234567890', '123-456-7890'), /Line 3.*line 2/)
    rejects(
      budgetTemplate + record.replace('9876543210', '123').replace('USD', 'EUR'),
      /one currency/,
    )
    assert.equal(
      parseBudgets(budgetTemplate + record.replace('1234567890', '1234567891')).length,
      2,
    )
  })
  it('pinpoints malformed rows without echoing user content', () => {
    rejects('\n\n', /nonempty/)
    rejects(head, /at least one/)
    rejects(head + '\n1,2,oops', /Line 2.*number of fields/)
    rejects(head + '\n1,2,"oops,USD,daily,1', /unclosed/)
    rejects(head + '\n1,2,"oops"x,USD,daily,1', /after a closing quote/)
    rejects(head + '\n1,2,oo"ps,USD,daily,1', /misplaced/)
    rejects(head + '\n1,2,abc\0,USD,daily,1', /UTF-8/)
    rejects(head + '\n1,2,\ufffd,USD,daily,1', /UTF-8/)
    rejects(head + '\n1,2,bad,USD,daily,1,200.00', /Quote names/)
    rejects(head + '\n1,2,bad,USD,daily,private', /^(?!.*private).*Line 2/)
    rejects(head + ',Notes\n' + record + ',"first\nsecond"\n1,2,Bad,USD,daily,0,', /Line 4/)
  })
  it('validates IDs, campaign names, amounts and controls before registration or comparison', () => {
    for (const campaignId of [
      0,
      1234567890123456,
      '',
      '0',
      '1'.repeat(41),
      '1.23e+16',
      '123.0',
      '123-456-7890',
      '="123"',
    ]) {
      assert.throws(() => cleanBudgetRow({ ...sample, campaignId }), BudgetImportError)
    }
    for (const name of [
      '',
      'bad\tlabel',
      'name\nname',
      '\u202eoffer',
      '\u200bname',
      '=formula',
      ' +sum',
      '@formula',
      '－2',
      'Ａ'.repeat(201),
    ]) {
      assert.throws(() => cleanBudgetRow({ ...sample, name }), BudgetImportError)
    }
    for (const cents of [NaN, Infinity, 1.01, '100', -10, 0, Number.MAX_SAFE_INTEGER + 1]) {
      assert.throws(() => cleanBudgetRow({ ...sample, cents }), BudgetImportError)
    }
    assert.throws(() => cleanBudgetRow({ ...sample, basis: 'monthly' }), BudgetImportError)
    assert.equal(cleanBudgetRow({ ...sample, name: ' 🎄 ' }).name, '🎄')
  })
  it('bounds rows, UTF-8 bytes and column count before returning any results', () => {
    const rows = Array.from({ length: 200 }, (_, i) => '1,' + (i + 1) + ',Sale,USD,daily,1')
    const text = [head, ...rows].join('\n')
    assert.equal(parseBudgets(text).length, 200)
    rejects(text + '\n1,201,Sale,USD,daily,1', /200 campaign/)
    const start = head + ',Notes\n' + record + ','
    const exact = start.padEnd(512 * 1024, 'x')
    assert.deepEqual(one(exact), sample)
    rejects(exact.slice(0, -1) + 'é', /512 KiB/)
    rejects(head + ','.repeat(507) + '\n' + record, /512 columns/)
  })
})
