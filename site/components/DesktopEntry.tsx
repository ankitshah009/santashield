'use client'
import { useSyncExternalStore } from 'react'
import Desk from './Desk'

function subscribe(notify: () => void) {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}
function reviewing() {
  return /^#(launch$|review=|judge=)/.test(location.hash)
}

export default function DesktopEntry({ children }: { children: React.ReactNode }) {
  const open = useSyncExternalStore(subscribe, reviewing, () => false)
  return open ? <Desk /> : children
}
