import Link from 'next/link'
import { ArrowLeft } from 'lucide-react'
import { notFound, redirect } from 'next/navigation'
import { session } from '../../lib/auth'
import Logout from '../auth/Logout'
import Inspector from './Inspector'
import './operator.css'

export const dynamic = 'force-dynamic'
export const metadata = { title: 'Receipt inspector · SantaShield by Aubric' }

export default async function OperatorPage() {
  if (process.env.SANTA_HOSTED !== '1') notFound()
  if ((await session())?.role !== 'operator') redirect('/login')
  return (
    <>
      <header className="mast">
        <div className="inspect-bar">
          <Link href="/review" prefetch={false}>
            <ArrowLeft />
            Launch review
          </Link>
          <Logout role="operator" />
        </div>
      </header>
      <main className="inspect">
        <div className="inspect-intro">
          <p>SantaShield by Aubric</p>
          <h1>Receipt inspector</h1>
          <p>Check a signed campaign record from another team or an earlier session.</p>
        </div>
        <Inspector />
      </main>
    </>
  )
}
