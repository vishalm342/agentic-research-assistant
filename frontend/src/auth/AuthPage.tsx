import {
  createUserWithEmailAndPassword,
  signInWithEmailAndPassword,
  signInWithPopup,
} from 'firebase/auth'
import { Eye, EyeOff } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Spinner } from '../components/ui'
import { Brand } from '../landing/Brand'
import { ROUTES } from '../landing/routes'
import { authMessage } from './errors'
import { auth, firebaseConfigured, googleProvider } from './firebase'
import '../landing/landing.css'

type Mode = 'sign-in' | 'sign-up'
type Busy = null | 'email' | 'google'

function GoogleIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden>
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  )
}

export function AuthPage({ mode }: { mode: Mode }) {
  const signUp = mode === 'sign-up'
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState<Busy>(null)
  const [error, setError] = useState<string | null>(
    firebaseConfigured ? null : 'Authentication is not configured. Set the VITE_FIREBASE_* variables.',
  )

  // Successful sign-in flips the auth state; the route guard in main.tsx then
  // sends the user to the app, so nothing else is needed here.
  async function run(kind: Exclude<Busy, null>, action: () => Promise<unknown>) {
    setBusy(kind)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError(authMessage(err))
      setBusy(null)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!auth) return
    if (signUp && password !== confirm) {
      setError('Passwords do not match.')
      return
    }
    void run('email', () =>
      signUp
        ? createUserWithEmailAndPassword(auth!, email.trim(), password)
        : signInWithEmailAndPassword(auth!, email.trim(), password),
    )
  }

  const disabled = busy !== null || !auth
  const toggle = (
    <button
      type="button"
      className="icon-btn icon-btn-sm auth-eye"
      onClick={() => setShow((v) => !v)}
      aria-label={show ? 'Hide password' : 'Show password'}
      aria-pressed={show}
    >
      {show ? <EyeOff size={15} /> : <Eye size={15} />}
    </button>
  )

  return (
    <div className="lp">
      <main className="lp-auth-page auth">
        <Brand />
        <h1>{signUp ? 'Create your account' : 'Welcome back'}</h1>
        <p>{signUp ? 'Start mapping your research with Arbor.' : 'Sign in to continue your research.'}</p>

        <button
          type="button"
          className="btn btn-secondary lp-btn auth-google"
          onClick={() => void run('google', () => signInWithPopup(auth!, googleProvider))}
          disabled={disabled}
        >
          {busy === 'google' ? <Spinner small /> : <GoogleIcon />}
          Continue with Google
        </button>

        <div className="auth-or" aria-hidden>
          <span>or</span>
        </div>

        <form className="auth-form" onSubmit={submit} noValidate>
          <label className="auth-field">
            <span>Email</span>
            <input
              className="input"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoFocus
            />
          </label>
          <label className="auth-field">
            <span>Password</span>
            <span className="auth-pw">
              <input
                className="input"
                type={show ? 'text' : 'password'}
                autoComplete={signUp ? 'new-password' : 'current-password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={signUp ? 6 : undefined}
                required
              />
              {toggle}
            </span>
            {signUp && <small>At least 6 characters.</small>}
          </label>
          {signUp && (
            <label className="auth-field">
              <span>Confirm password</span>
              <input
                className="input"
                type={show ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                required
              />
            </label>
          )}

          {error && (
            <div className="auth-error" role="alert">
              {error}
            </div>
          )}

          <button type="submit" className="btn btn-primary lp-btn" disabled={disabled || !email || !password}>
            {busy === 'email' && <Spinner small />}
            {signUp ? 'Create account' : 'Sign in'}
          </button>
        </form>

        <p className="auth-switch">
          {signUp ? 'Already have an account? ' : 'New to Arbor? '}
          <a href={signUp ? ROUTES.signIn : ROUTES.signUp}>{signUp ? 'Sign in' : 'Create an account'}</a>
        </p>
      </main>
    </div>
  )
}
