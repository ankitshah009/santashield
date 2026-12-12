import { connection } from 'next/server'
import { notFound } from 'next/navigation'
import { Review } from '../workspace/Controls'

export const metadata = { title: 'Review a budget | SantaShield by Aubric' }
export default async function ApprovalPage() {
  await connection()
  if (process.env.SANTA_HOSTED !== '1') notFound()
  return <Review />
}
