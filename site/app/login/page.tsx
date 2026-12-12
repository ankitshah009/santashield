import { connection } from 'next/server'
import { redirect } from 'next/navigation'
import { operatorEnabled, session, workosEnabled } from '../../lib/auth'
import UseCase from '../../components/UseCase'

export const metadata = {
  title: 'SantaShield by Aubric | Campaign approvals for media buyers',
  description:
    'Request client approval and compare ad campaign exports against the exact budget, currency and period approved.',
}

export default async function Login({
  searchParams,
}: {
  searchParams: Promise<{ workos?: string }>
}) {
  await connection()
  if (process.env.SANTA_HOSTED !== '1') redirect('/')
  const user = await session()
  return (
    <UseCase
      role={user?.role}
      operator={operatorEnabled()}
      workos={await workosEnabled()}
      failed={(await searchParams).workos === 'failed'}
    />
  )
}
