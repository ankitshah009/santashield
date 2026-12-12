import { notFound } from 'next/navigation'
import Grok from './Grok'

export const metadata = {
  title: 'Check an order with Grok Bot | SantaShield by Aubric',
  description:
    'Connect Grok Bot to SantaShield and compare a holiday checkout or ad budget with the original approval.',
}
export const dynamic = 'force-dynamic'

export default function GrokPage() {
  if (process.env.SANTA_HOSTED !== '1') notFound()
  return <Grok />
}
