'use client'

import { useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Banknote,
  Check,
  ChevronRight,
  CircleCheck,
  CircleX,
  Gift,
  Landmark,
  Repeat2,
  RotateCcw,
  ScanLine,
} from 'lucide-react'
import { approved, comparePurchase, type Purchase } from '../lib/personal'
import p from './personal.module.css'

const scenarios = [
  {
    label: 'Different payee',
    icon: Landmark,
    change: { account: 'NP-1226' },
    reason: 'The payment account changed by one digit.',
  },
  {
    label: 'Monthly charge',
    icon: Repeat2,
    change: { recurring: true },
    reason: 'You approved a single purchase. Checkout would charge you every month.',
  },
  {
    label: 'Extra zero',
    icon: Banknote,
    change: { amountCents: 500_000 },
    reason: 'The checkout total is ten times the approved amount.',
  },
]
const rows = [
  ['supplier', 'Seller'],
  ['quantity', 'Quantity'],
  ['account', 'Payee account'],
  ['amountCents', 'Total'],
  ['recurring', 'Frequency'],
] as const
function display(order: Purchase, key: keyof Purchase) {
  if (key === 'amountCents')
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: order.currency,
      maximumFractionDigits: 0,
    }).format(order.amountCents / 100)
  if (key === 'recurring') return order.recurring ? 'Monthly' : 'Once'
  if (key === 'quantity') return order.quantity + ' toys'
  return order[key]
}
export default function PersonalAgent() {
  const [index, setIndex] = useState(0)
  const [stage, setStage] = useState<'review' | 'blocked' | 'restored'>('review')
  const choice = scenarios[index]
  const actual: Purchase =
    stage === 'restored' ? { ...approved } : { ...approved, ...choice.change }
  const differences = comparePurchase(actual)
  const matches = differences.length === 0
  function choose(i: number) {
    setIndex(i)
    setStage('review')
  }
  return (
    <section className={p.section} id="personal-agent" aria-labelledby="personal-title">
      <div className={p.intro}>
        <div className={p.eyebrow}>
          <span />
          Personal agents
        </div>
        <h2 id="personal-title">
          You approved $500. <em>Who gets it?</em>
        </h2>
        <p>
          Imagine your agent is buying gifts for a toy drive. It signed in to the right store, but
          the checkout changed. Would it catch the difference before paying?
        </p>
        <div className={p.choices} aria-label="Choose what changed" role="group">
          {scenarios.map(({ label, icon: Icon }, i) => (
            <button key={label} type="button" aria-pressed={i === index} onClick={() => choose(i)}>
              <Icon />
              {label}
              <ChevronRight />
            </button>
          ))}
        </div>
        <a href="/grok">
          Check this order with Grok Bot <ArrowUpRight />
        </a>
      </div>
      <div className={p.docket}>
        <div className={p.order}>
          <div className={p.art}>
            <Gift />
          </div>
          <div>
            <strong>Holiday toy drive</strong>
            <small>Example order · NP-042</small>
          </div>
          <span>{stage === 'review' ? 'Review' : matches ? 'Matched' : 'Blocked'}</span>
        </div>
        <table aria-label="Approved order and proposed checkout">
          <thead>
            <tr>
              <th scope="col">Order details</th>
              <th scope="col">Approved</th>
              <th scope="col">Checkout</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([key, name]) => (
              <tr key={key}>
                <th scope="row">{name}</th>
                <td>{display(approved, key)}</td>
                <td data-diff={stage === 'blocked' && differences.includes(key)}>
                  {display(actual, key)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div aria-live="polite">
          {stage !== 'review' && (
            <div id="personal-result" className={p.result} data-pass={matches}>
              {matches ? <CircleCheck /> : <CircleX />}
              <div>
                <strong>{matches ? 'Matches the approved order' : 'Blocked before payment'}</strong>
                <p>
                  {matches
                    ? 'All six fields match, including the currency. No order was placed.'
                    : choice.reason}
                </p>
              </div>
            </div>
          )}
        </div>
        {stage === 'review' ? (
          <button
            id="personal-verify"
            className="main-action"
            onClick={() => setStage(matches ? 'restored' : 'blocked')}
          >
            <ScanLine /> Check the order <ArrowRight />
          </button>
        ) : stage === 'blocked' ? (
          <button
            id="personal-restore"
            className="main-action"
            onClick={() => setStage('restored')}
          >
            <Check /> Restore and recheck
          </button>
        ) : (
          <button
            className="light"
            id="personal-reset"
            onClick={() => choose((index + 1) % scenarios.length)}
          >
            <RotateCcw /> Try another change
          </button>
        )}
        <small className={p.disclosure}>
          Runs on this device with fictional data. No payments are sent.
        </small>
      </div>
    </section>
  )
}
