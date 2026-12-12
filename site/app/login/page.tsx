import { connection } from 'next/server'
import { redirect } from 'next/navigation'
import { operatorEnabled, session, workosEnabled } from '../../lib/auth'
import UseCase from '../../components/UseCase'

export const metadata = {
  title: 'SantaShield by Aubric | Campaign approvals for media buyers',
  description:
    'Compare your approved ad with the publisher’s saved copy, destination and budget. Review a $45,000 discrepancy before launch.',
}

export default async function Login({
  searchParams,
}: {
  searchParams: Promise<{ workos?: string }>
}) {
  await connection()
  if (process.env.SANTA_HOSTED !== '1' || (await session())) redirect('/')
  return (
    <UseCase
      operator={operatorEnabled()}
      workos={await workosEnabled()}
      failed={(await searchParams).workos === 'failed'}
    />
  )
}
