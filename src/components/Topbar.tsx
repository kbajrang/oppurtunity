import { useState } from 'react'
import { NavLink } from 'react-router-dom'
import { BookOpen, Compass, Files, Globe2, Home, LogOut, Map, Menu, Search, Sparkles, X } from 'lucide-react'
import { useAuth } from '../lib/auth'

const navLinks = [
  { label: 'Home', to: '/', icon: Home },
  { label: 'Explore', to: '/explore', icon: Compass },
  { label: 'Opportunities', to: '/opportunities', icon: Sparkles },
  { label: 'Documents', to: '/documents', icon: Files },
  { label: 'Maps', to: '/maps', icon: Map },
  { label: 'Research', to: '/research', icon: BookOpen },
  { label: 'Search', to: '/search', icon: Search },
]

export default function Topbar() {
  const [open, setOpen] = useState(false)
  const { user, authRequired, loginWithGoogle, logout } = useAuth()
  return (
    <header className="topnav">
      <div className="topnav-inner">
        <NavLink to="/" className="brand" onClick={() => setOpen(false)}>
          <span className="brand-mark"><Globe2 size={16} strokeWidth={2.2} /></span>
          <span>webmap<span className="brand-period">.</span></span>
        </NavLink>
        <nav className="topnav-links" aria-label="Primary navigation">
          {navLinks.map(({ label, to, icon: Icon }) => (
            <NavLink key={label} to={to} end={to === '/'} className={({ isActive }) => `topnav-link${isActive ? ' active' : ''}`}>
              <Icon size={15} strokeWidth={1.9} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        {authRequired && (
          <div className="topnav-auth">
            {user ? (
              <>
                <span className="user-pill" title={user.email}>
                  {user.avatar_url && <img src={user.avatar_url} alt="" referrerPolicy="no-referrer" />}
                  <span>{user.name || user.email}</span>
                </span>
                <button type="button" className="signout-btn" onClick={() => void logout()} title="Sign out">
                  <LogOut size={14} />
                  <span>Sign out</span>
                </button>
              </>
            ) : (
              <button type="button" className="signin-mini-btn" onClick={loginWithGoogle}>Sign in</button>
            )}
          </div>
        )}
        <button type="button" className="topnav-toggle" aria-label={open ? 'Close navigation' : 'Open navigation'} onClick={() => setOpen((v) => !v)}>
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      {open && (
        <nav className="topnav-mobile" aria-label="Mobile navigation">
          {navLinks.map(({ label, to, icon: Icon }) => (
            <NavLink key={label} to={to} end={to === '/'} onClick={() => setOpen(false)} className={({ isActive }) => `topnav-link${isActive ? ' active' : ''}`}>
              <Icon size={16} strokeWidth={1.9} />
              <span>{label}</span>
            </NavLink>
          ))}
          {authRequired && user && (
            <button type="button" className="topnav-link" onClick={() => { setOpen(false); void logout() }}>
              <LogOut size={16} strokeWidth={1.9} />
              <span>Sign out ({user.email})</span>
            </button>
          )}
        </nav>
      )}
    </header>
  )
}
