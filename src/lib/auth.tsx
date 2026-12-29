import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Globe2, ShieldCheck } from 'lucide-react'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'
const TOKEN_KEY = 'webmap_auth_token'

export interface AuthUser {
  id: number
  email: string
  name: string | null
  avatar_url: string | null
}

interface AuthContextValue {
  user: AuthUser | null
  loading: boolean
  authRequired: boolean
  error: string
  loginWithGoogle: () => void
  logout: () => Promise<void>
  refresh: () => Promise<void>
}

export function getAuthToken(): string {
  try {
    return window.localStorage.getItem(TOKEN_KEY) ?? ''
  } catch {
    return ''
  }
}

export function setAuthToken(token: string): void {
  try {
    window.localStorage.setItem(TOKEN_KEY, token)
  } catch {
    // Ignore storage quota errors in restricted environments.
  }
}

export function clearAuthToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_KEY)
  } catch {
    // Ignore storage errors.
  }
}

export function authHeaders(): Record<string, string> {
  const token = getAuthToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export function appendAuthToken(url: string): string {
  const token = getAuthToken()
  if (!token) return url
  const sep = url.includes('?') ? '&' : '?'
  return `${url}${sep}token=${encodeURIComponent(token)}`
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  loading: true,
  authRequired: false,
  error: '',
  loginWithGoogle: () => {},
  logout: async () => {},
  refresh: async () => {},
})

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)
  const [authRequired, setAuthRequired] = useState(false)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const response = await fetch(`${API_BASE}/auth/me`, { headers: authHeaders() })
      if (!response.ok) throw new Error(`Auth check failed (${response.status})`)
      const data = await response.json()
      setAuthRequired(Boolean(data.auth_required))
      setUser(data.authenticated && data.user ? data.user : null)
      if (data.auth_required && !data.authenticated) {
        clearAuthToken()
      }
    } catch {
      // Allow local/offline views to surface normal API errors instead of blocking.
      setAuthRequired(false)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const loginWithGoogle = useCallback(() => {
    window.location.href = `${API_BASE}/auth/google/login`
  }, [])

  const logout = useCallback(async () => {
    try {
      await fetch(`${API_BASE}/auth/logout`, { method: 'POST', headers: authHeaders() })
    } catch {
      // Clear local session regardless of network errors.
    }
    clearAuthToken()
    setUser(null)
    if (authRequired) {
      window.location.href = '/'
    }
  }, [authRequired])

  return (
    <AuthContext.Provider value={{ user, loading, authRequired, error, loginWithGoogle, logout, refresh }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}

export function AuthCallback() {
  const navigate = useNavigate()
  const { refresh } = useAuth()
  const [message, setMessage] = useState('Completing Google sign-in…')

  useEffect(() => {
    const hash = window.location.hash.replace(/^#/, '')
    const params = new URLSearchParams(hash)
    const err = params.get('error')
    const code = params.get('code')
    if (err) {
      setMessage(`Sign-in could not be completed (${err}). Please try again.`)
      return
    }
    if (!code) {
      navigate('/', { replace: true })
      return
    }
    let active = true
    fetch(`${API_BASE}/auth/exchange`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    })
      .then(async (r) => {
        const body = await r.json().catch(() => ({}))
        if (!r.ok || !body.token) throw new Error(body.detail || 'Could not complete sign-in.')
        setAuthToken(body.token)
        await refresh()
        if (active) navigate('/', { replace: true })
      })
      .catch((e) => {
        if (active) setMessage((e as Error).message)
      })
    return () => {
      active = false
    }
  }, [navigate, refresh])

  return (
    <section className="auth-gate">
      <div className="auth-card">
        <span className="brand-mark"><Globe2 size={18} strokeWidth={2.2} /></span>
        <h1>Signing you in</h1>
        <p>{message}</p>
      </div>
    </section>
  )
}

export function SignInGate() {
  const { loginWithGoogle } = useAuth()
  return (
    <section className="auth-gate">
      <div className="auth-card">
        <span className="brand-mark"><Globe2 size={20} strokeWidth={2.2} /></span>
        <h1>Sign in to WebMap</h1>
        <p>Sign in with Google to save your explored websites, extracted documents, opportunities, and research projects privately to your account.</p>
        <button type="button" className="google-signin-btn" onClick={loginWithGoogle}>
          <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
            <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.2-2.27H12v4.51h6.47a5.54 5.54 0 0 1-2.4 3.63v3h3.88c2.27-2.09 3.54-5.17 3.54-8.87Z" />
            <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.94-2.91l-3.88-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.72-4.96H1.29v3.09A12 12 0 0 0 12 24Z" />
            <path fill="#FBBC05" d="M5.28 14.28A7.2 7.2 0 0 1 4.9 12c0-.79.14-1.56.38-2.28V6.63H1.29A12 12 0 0 0 0 12c0 1.94.46 3.77 1.29 5.37l3.99-3.09Z" />
            <path fill="#EA4335" d="M12 4.76c1.76 0 3.34.61 4.59 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.63l3.99 3.09C6.23 6.87 8.88 4.76 12 4.76Z" />
          </svg>
          <span>Continue with Google</span>
        </button>
        <small className="auth-footnote"><ShieldCheck size={14} /> Your crawled sites and projects stay private to your Google account.</small>
      </div>
    </section>
  )
}
