import type { Metadata } from 'next'
import './globals.css'
import './dialogs.css'
import './budget.css'
export const metadata: Metadata = {
  title: 'SantaShield — Campaign review by Aubric',
  description:
    'Collect client decisions, compare campaign budgets and export a review record before launching ads.',
  icons: { icon: '/static/mark.svg' },
  robots: { index: false, follow: false },
}
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body data-hosted={process.env.SANTA_HOSTED === '1' ? 'true' : undefined}>{children}</body>
    </html>
  )
}
