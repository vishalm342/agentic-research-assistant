/* eslint-disable react-refresh/only-export-components */
import { onAuthStateChanged, signOut as fbSignOut, type User } from 'firebase/auth'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { auth } from './firebase'

type AuthState =
  | { status: 'loading'; user: null }
  | { status: 'signed-in'; user: User }
  | { status: 'signed-out'; user: null }

const AuthContext = createContext<AuthState>({ status: 'loading', user: null })

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(() =>
    auth ? { status: 'loading', user: null } : { status: 'signed-out', user: null },
  )
  useEffect(() => {
    if (!auth) return
    return onAuthStateChanged(auth, (user) =>
      setState(user ? { status: 'signed-in', user } : { status: 'signed-out', user: null }),
    )
  }, [])
  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

export async function signOut() {
  if (auth) await fbSignOut(auth)
}
