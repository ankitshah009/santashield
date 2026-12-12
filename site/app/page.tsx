import { connection } from 'next/server'
import { redirect } from 'next/navigation'
import { session } from '../lib/auth'
import Desk from '../components/Desk'
import DesktopEntry from '../components/DesktopEntry'
import UseCase from '../components/UseCase'
export default async function Page() {
  await connection()
  if (process.env.SANTA_HOSTED === '1') {
    const user = await session()
    if (!user) redirect('/login')
    return <Desk role={user.role} />
  }
  return (
    <DesktopEntry>
      <UseCase desktop />
    </DesktopEntry>
  )
}
