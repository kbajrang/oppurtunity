import { NavLink } from 'react-router-dom'
import { BookOpen, ChevronDown, Compass, Files, Globe2, LayoutDashboard, Map, Search, Settings2, Sparkles } from 'lucide-react'

const primaryLinks = [
  { label: 'Overview', to: '/', icon: LayoutDashboard },
  { label: 'Explore website', to: '/explore', icon: Compass },
  { label: 'Website maps', to: '/maps', icon: Map },
]
const libraryLinks = [
  { label: 'Discover opportunities', to: '/opportunities', icon: Sparkles },
  { label: 'Extracted documents', to: '/documents', icon: Files },
  { label: 'Search everything', to: '/search', icon: Search },
]

export default function Sidebar() {
  return <aside className="sidebar">
    <NavLink to="/" className="brand"><span className="brand-mark"><Globe2 size={19} strokeWidth={2.1} /></span><span>webmap<span className="brand-period">.</span></span></NavLink>
    <button className="workspace-switcher"><span className="workspace-avatar">W</span><span className="workspace-copy"><strong>Workspace</strong><small>Personal space</small></span><ChevronDown size={15} /></button>
    <div className="side-section"><span className="side-label">WORKSPACE</span><nav className="side-nav">{primaryLinks.map(({ label, to, icon: Icon }) => <NavLink key={label} to={to} className={({ isActive }) => `side-link${isActive ? ' active' : ''}`}><Icon size={17} strokeWidth={1.8} /><span>{label}</span></NavLink>)}</nav></div>
    <div className="side-section library-section"><span className="side-label">DISCOVER</span><nav className="side-nav">{libraryLinks.map(({ label, to, icon: Icon }) => <NavLink key={label} to={to} className={({ isActive }) => `side-link${isActive ? ' active' : ''}`}><Icon size={17} strokeWidth={1.8} /><span>{label}</span></NavLink>)}</nav></div>
    <div className="sidebar-bottom"><div className="plan-card"><div className="plan-icon"><BookOpen size={15} /></div><strong>A little more room?</strong><p>Your workspace is ready to grow with you.</p><button>Explore plans <span>↗</span></button><div className="plan-decoration" /></div><NavLink to="/settings" className="side-link settings-link"><Settings2 size={17} strokeWidth={1.8} /><span>Settings</span></NavLink><div className="profile-row"><span className="profile-avatar">S</span><span className="profile-copy"><strong>Sam Rivera</strong><small>Personal workspace</small></span><button aria-label="Open profile menu"><ChevronDown size={15} /></button></div></div>
  </aside>
}
