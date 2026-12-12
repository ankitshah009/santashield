'use client'

import { useRef, useState, type FormEvent } from 'react'
import Link from 'next/link'
import { ArrowRight, FileCheck2, KeyRound, LoaderCircle, LogOut, X } from 'lucide-react'
import Files from '../../components/Files'
import type { Role } from '../../lib/auth'
import styles from '../login/login.module.css'

// Keep the current tab's review reference separate from the encrypted checkpoint.
// All access and role checks still run on the server on every review request.
const activeReview = 'santashield:active-review'

export function rememberReview(id?: string) {
  try {
    if (id) sessionStorage.setItem(activeReview, id)
    else sessionStorage.removeItem(activeReview)
  } catch {
    // The demo also works with tab storage disabled.
  }
}

export function rememberedReview() {
  try {
    const id = sessionStorage.getItem(activeReview)
    if (id && /^[a-f0-9]{32}$/.test(id) && localStorage.getItem('santashield:review:' + id))
      return id
  } catch {
    // Without a saved reference, open a new example in this session.
  }
  return null
}

async function submit(route: 'session' | 'logout', body: object) {
  const response = await fetch('/auth/' + route, {
    method: 'POST',
    cache: 'no-store',
    redirect: 'error',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-SantaShield': 'login' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
  })
  return response.status
}

export default function Logout({ role }: { role: Role }) {
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)
  async function logout() {
    if (pending) return
    setPending(true)
    try {
      if ((await submit('logout', {})) !== 200) throw new Error()
    } catch {
      setPending(false)
      setFailed(true)
      return
    }
    try {
      for (const name of Object.keys(localStorage)) {
        if (name.startsWith('santashield:review:')) localStorage.removeItem(name)
      }
    } catch {
      // Browser storage can be disabled. The server has already cleared the session cookie.
    }
    rememberReview()
    window.location.replace('/login')
  }
  return (
    <button
      type="button"
      id="logout"
      className={styles.logout}
      aria-label="Sign out"
      title={failed ? 'Sign out failed. Retry' : 'Sign out of ' + role + ' session'}
      onClick={logout}
      disabled={pending}
    >
      {failed ? 'Retry sign out' : <span>{role === 'operator' ? 'Operator' : 'Reviewer'}</span>}
      <LogOut aria-hidden />
    </button>
  )
}

function useSignIn() {
  const [pending, setPending] = useState<Role | null>(null)
  const [error, setError] = useState('')
  async function enter(role: Role, code?: string) {
    if (pending) return
    setError('')
    setPending(role)
    try {
      const status = await submit('session', role === 'operator' ? { role, code } : { role })
      if (status === 200) {
        rememberReview()
        window.location.replace(role === 'operator' ? '/operator' : '/review')
        return
      }
      setError(
        status === 401
          ? 'That access code did not match. Try again.'
          : 'Could not open a session. Try again shortly.',
      )
    } catch {
      setError('Check your connection and try again.')
    }
    setPending(null)
  }
  return { pending, error, setError, enter }
}

export function AccessControls({ operator, workos }: { operator: boolean; workos: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { pending, error, setError, enter } = useSignIn()
  function operatorLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const code = String(new FormData(event.currentTarget).get('code') ?? '').trim()
    if (!code) {
      setError('Enter your operator access code.')
      return
    }
    event.currentTarget.reset()
    void enter('operator', code)
  }
  return (
    <>
      {workos && (
        <a className={styles.workos} href="/auth/workos" id="workos-sign-in">
          Sign in with WorkOS
          <ArrowRight aria-hidden />
        </a>
      )}
      {operator && (
        <>
          <button
            type="button"
            id="operator-toggle"
            className={styles.operator}
            disabled={!!pending}
            aria-haspopup="dialog"
            onClick={() => {
              setError('')
              dialog.current?.showModal()
            }}
          >
            <KeyRound aria-hidden />
            Operator sign-in
          </button>
          <dialog
            ref={dialog}
            className={styles.dialog}
            aria-labelledby="operator-title"
            onCancel={(event) => {
              if (pending) event.preventDefault()
            }}
            onClose={() => {
              setError('')
              dialog.current?.querySelector('form')?.reset()
            }}
          >
            <form onSubmit={operatorLogin}>
              <div className={styles.modalHeader}>
                <h2 id="operator-title">Operator sign-in</h2>
                <button
                  className="x"
                  type="button"
                  aria-label="Close"
                  onClick={() => dialog.current?.close()}
                  disabled={!!pending}
                >
                  <X />
                </button>
              </div>
              <p>Use your SantaShield access code to open the receipt inspector.</p>
              <label htmlFor="operator-code">Operator access code</label>
              <input
                type="password"
                name="code"
                id="operator-code"
                required
                autoComplete="current-password"
                spellCheck={false}
                maxLength={256}
                disabled={!!pending}
              />
              {error && (
                <p role="alert" id="login-error" className={styles.error}>
                  {error}
                </p>
              )}
              <button
                type="submit"
                id="operator-sign-in"
                className={styles.try}
                disabled={!!pending}
              >
                {pending === 'operator' ? (
                  <>
                    Signing in
                    <LoaderCircle className="spin" />
                  </>
                ) : (
                  <>
                    Sign in
                    <ArrowRight aria-hidden />
                  </>
                )}
              </button>
            </form>
          </dialog>
        </>
      )}
    </>
  )
}

// Public key for the Evergreen sample only, pinned independently of the files
// the reviewer chooses. Opening the checker does not start a session.
const sample = {
  approval_key: 'e4436109fee15ff71771ff80c54fc5d6986dbed3b5fc8346800759d9860ca3cf',
  witness_key: '',
  audit_key: '',
  vault_status: 'disabled',
  grok: false,
  sealing: false,
} as const

export function CampaignDemo({ desktop, role }: { desktop: boolean; role?: Role }) {
  const { pending, error, enter } = useSignIn()
  if (!desktop && role)
    return (
      <a href="/review" id="try-campaign" className={styles.adDemo}>
        Open demo <ArrowRight aria-hidden />
      </a>
    )
  return (
    <>
      <button
        type="button"
        id="try-campaign"
        className={desktop ? styles.secondary : styles.adDemo}
        disabled={!!pending}
        onClick={() => {
          if (desktop) window.location.hash = 'launch'
          else void enter('reviewer')
        }}
      >
        {pending ? 'Opening…' : 'Try the demo'}
        {pending ? (
          <LoaderCircle className="spin" aria-hidden />
        ) : (
          !desktop && <ArrowRight aria-hidden />
        )}
      </button>
      {error && (
        <p role="alert" id="review-error" className={styles.error}>
          {error}
        </p>
      )}
    </>
  )
}

export function LoginControls({ desktop }: { desktop: boolean }) {
  const [files, setFiles] = useState(false)
  return (
    <div className={styles.entry}>
      {!desktop && (
        <Link className={styles.try} id="try-scenario" href="/scenario" prefetch={false}>
          Test the $5,000 limit <ArrowRight aria-hidden />
        </Link>
      )}
      <Link
        className={desktop ? styles.try : styles.secondary}
        id="open-budgets"
        href={desktop ? 'https://santashield.vercel.app/workspace' : '/workspace'}
        prefetch={false}
      >
        Open workspace {desktop && <ArrowRight aria-hidden />}
      </Link>
      {desktop && <CampaignDemo desktop />}
      <button
        type="button"
        id="check-export"
        className={styles.fileLink}
        aria-haspopup="dialog"
        onClick={() => setFiles(true)}
      >
        <FileCheck2 aria-hidden />
        Check my files with a signed Aubric approval
      </button>
      {files && <Files config={sample} open onClose={() => setFiles(false)} />}
    </div>
  )
}
