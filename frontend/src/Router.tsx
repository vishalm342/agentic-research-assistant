import { useEffect } from 'react'
import App from './App.tsx'
import { useAuth } from './auth/AuthContext'
import { AuthPage } from './auth/AuthPage'
import { Spinner } from './components/ui'
import { LandingPage } from './landing/LandingPage'
import { ROUTES } from './landing/routes'

// The workspace used to live at "/", so keep old session links (/#/s/<id>) working.
if (window.location.pathname === ROUTES.home && window.location.hash.startsWith('#/s/')) {
  const { search, hash } = window.location
  history.replaceState(null, '', `${ROUTES.app}${search}${hash}`)
}

const requested = window.location.pathname.replace(/\/+$/, '') || ROUTES.home
const isAuthPage = (path: string) => path === ROUTES.signIn || path === ROUTES.signUp

/** Picks the page for the URL and applies the auth guards. */
export function Router() {
  const auth = useAuth()
  // Signed-in users skip the auth pages; signed-out users can't open the app.
  // After a successful sign-in on a guarded page the status flips and the
  // user lands on the app without a reload.
  const path =
    auth.status === 'signed-in' && isAuthPage(requested)
      ? ROUTES.app
      : auth.status === 'signed-out' && requested !== ROUTES.home && !isAuthPage(requested)
        ? ROUTES.signIn
        : requested

  useEffect(() => {
    if (window.location.pathname !== path) {
      const keepHash = path === requested || path === ROUTES.app
      history.replaceState(null, '', path + (keepHash ? window.location.hash : ''))
    }
  }, [path])

  if (path === ROUTES.home) return <LandingPage />
  // A neutral splash until Firebase restores the session, so guarded pages
  // never flash the wrong content.
  if (auth.status === 'loading') {
    return (
      <div className="auth-splash">
        <Spinner />
      </div>
    )
  }
  if (isAuthPage(path)) return <AuthPage key={path} mode={path === ROUTES.signIn ? 'sign-in' : 'sign-up'} />
  return <App />
}
