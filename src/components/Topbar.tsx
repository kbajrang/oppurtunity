import { useState } from 'react'
import { NavLink } from 'react-router-dom'
import { BookOpen, Compass, Files, Globe2, Home, Map, Menu, Search, Sparkles, X } from 'lucide-react'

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
        </nav>
      )}
    </header>
  )
}
