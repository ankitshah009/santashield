import { connection } from 'next/server'
import { redirect } from 'next/navigation'
import { operatorEnabled, session, workosEnabled } from '../lib/auth'
import { LegacyReviewRedirect } from '../components/Desk'
import DesktopEntry from '../components/DesktopEntry'
import UseCase from '../components/UseCase'
export default async function Page() {
  await connection()
  if (process.env.SANTA_HOSTED === '1') {
    const user = await session()
    if (!user) redirect('/login')
    return (
      <>
        <LegacyReviewRedirect />
        <UseCase role={user.role} operator={operatorEnabled()} workos={await workosEnabled()} />
      </>
    )
  }
  return (
    <DesktopEntry>
      <UseCase desktop />
    </DesktopEntry>
  )
}
