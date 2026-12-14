import { Bell, Command, Menu, Search } from 'lucide-react'
export default function Topbar({ onMenu, title = 'Overview' }: { onMenu: () => void; title?: string }) {
  return <header className="topbar"><button className="mobile-menu icon-button" aria-label="Open navigation" onClick={onMenu}><Menu size={19} /></button><div className="breadcrumb"><span>Workspace</span><span className="crumb-divider">/</span><strong>{title}</strong></div><div className="topbar-actions"><button className="top-search"><Search size={15} /><span>Search anything...</span><kbd><Command size={11} /> K</kbd></button><button className="icon-button notification-button" aria-label="Notifications"><Bell size={17} /><i /></button><span className="top-avatar">S</span></div></header>
}
