import { connection } from 'next/server'
import { redirect } from 'next/navigation'
import Register from './Register'

export const metadata = { title: 'Budget approvals | SantaShield by Aubric' }
export default async function WorkspacePage() {
  await connection()
  if (process.env.SANTA_HOSTED !== '1') redirect('https://santashield.vercel.app/workspace')
  return <Register />
}
