import { notFound, redirect } from 'next/navigation'
import Desk from '../../components/Desk'
import { session } from '../../lib/auth'

export const dynamic = 'force-dynamic'
export const metadata = { title: 'Campaign review · SantaShield by Aubric' }

export default async function ReviewPage() {
  if (process.env.SANTA_HOSTED !== '1') notFound()
  const user = await session()
  if (!user) redirect('/login')
  return <Desk role={user.role} />
}
