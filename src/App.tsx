import { lazy, Suspense, useEffect, useState, type FormEvent } from 'react'
import { Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight, ArrowUpRight, CircleHelp, FileText, Globe2, HeartHandshake, Layers3, Settings2 } from 'lucide-react'
import Topbar from './components/Topbar'
import StatCard from './components/StatCard'
import { AuthCallback, AuthProvider, SignInGate, authHeaders, useAuth } from './lib/auth'
import ExplorationWorkspace from './features/exploration/ExplorationWorkspace'
import { defaultExplorationConfig } from './features/exploration/types'
import { validateWebsiteUrl } from './features/exploration/url'
import ContentExplorer from './features/exploration/ContentExplorer'
import DocumentsExplorer from './features/exploration/DocumentsExplorer'
import OpportunityExplorer from './features/exploration/OpportunityExplorer'
import ResearchWorkspace from './features/ResearchWorkspace'
import SearchEverything from './features/SearchEverything'
const WebsiteMaps = lazy(() => import('./features/WebsiteMaps'))
const CombinedResearchMap = lazy(() => import('./features/CombinedResearchMap'))

function AppRoutes() {
  const { user, loading, authRequired } = useAuth()
  const location = useLocation()
  if (location.pathname === '/auth/callback') {
    return <Routes><Route path="/auth/callback" element={<AuthCallback />} /></Routes>
  }
  if (loading) {
    return <div className="map-empty">Loading your workspace…</div>
  }
  if (authRequired && !user) {
    return <SignInGate />
  }
  return <Routes><Route path="/" element={<Dashboard />} /><Route path="/auth/callback" element={<AuthCallback />} /><Route path="/explore" element={<ExplorationWorkspace />} /><Route path="/content/:crawlId" element={<ContentExplorer />} /><Route path="/documents" element={<DocumentsExplorer />} /><Route path="/documents/:crawlId" element={<DocumentsExplorer />} /><Route path="/opportunities" element={<OpportunityExplorer />} /><Route path="/opportunities/:crawlId" element={<OpportunityExplorer />} /><Route path="/research" element={<ResearchWorkspace />} /><Route path="/research/map" element={<Suspense fallback={<div className="map-empty">Loading combined research map…</div>}><CombinedResearchMap /></Suspense>} /><Route path="/search" element={<SearchEverything />} /><Route path="/maps" element={<Suspense fallback={<div className="map-empty">Loading website maps…</div>}><WebsiteMaps /></Suspense>} /><Route path="/maps/:crawlId" element={<Suspense fallback={<div className="map-empty">Loading website map…</div>}><WebsiteMaps /></Suspense>} /><Route path="*" element={<ComingSoon title="Page not found" />} /></Routes>
}

function App() {
  return <AuthProvider><div className="app-shell"><Topbar /><main className="main-shell"><div className="page-wrap"><AppRoutes /></div></main></div></AuthProvider>
}

function Dashboard() {
  const [url, setUrl] = useState('')
  const [notice, setNotice] = useState('')
  const [recent,setRecent]=useState<{id:string;domain:string;start_url:string;status:string;pages_discovered:number;documents_discovered:number;extracted_count:number;created_at:string}[]>([])
  const [stats,setStats]=useState({websites:0,pages:0,documents:0,opportunities:0})
  const navigate = useNavigate()
  useEffect(()=>{let active=true;const api=import.meta.env.VITE_API_BASE_URL??'/api';const headers=authHeaders();Promise.all([fetch(`${api}/crawls?limit=8`,{headers}).then(r=>r.json()),fetch(`${api}/statistics`,{headers}).then(r=>r.json())]).then(([crawls,actual])=>{if(!active)return;setRecent(crawls.items??[]);setStats(actual)}).catch(()=>{});return()=>{active=false}},[])
  function handleExplore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = url.trim()
    if (!value) { setNotice('Enter a website address to get started.'); return }
    const result = validateWebsiteUrl(value)
    if (!result.ok) { setNotice(result.error); return }
    navigate('/explore', { state: { url: result.url, config: defaultExplorationConfig } })
  }
  return <div className="dashboard">
    <section className="welcome-row"><div><h1>WebMap</h1><p className="welcome-copy">Enter a website to find its grants, tenders, vacancies and documents.</p></div></section>
    <section className="start-card"><form className="url-form" onSubmit={handleExplore}><Globe2 size={20} className="url-icon" /><input aria-label="Website URL" value={url} onChange={(e) => { setUrl(e.target.value); setNotice('') }} placeholder="https://example.org" /><button type="submit">Explore website <ArrowRight size={16} /></button></form>{notice && <div className="form-notice" role="status"><CircleHelp size={16} />{notice}</div>}</section>
    <section className="stats-grid" aria-label="Statistics"><StatCard label="Websites explored" value={String(stats.websites)} note="" icon={Globe2} tone="#56806a" tint="#eaf2ec" /><StatCard label="Pages discovered" value={String(stats.pages)} note="" icon={Layers3} tone="#7188a4" tint="#edf1f6" /><StatCard label="Documents found" value={String(stats.documents)} note="" icon={FileText} tone="#a78157" tint="#f6f0e8" /><StatCard label="Opportunities" value={String(stats.opportunities)} note="" icon={HeartHandshake} tone="#99768e" tint="#f4eef3" /></section>
    <section className="recent-section"><div className="recent-heading"><h2>Recent websites</h2><button className="view-all" onClick={() => navigate('/research')}>Research workspace <ArrowRight size={16} /></button></div><div className="exploration-table"><div className="table-header"><span>Website</span><span>Pages</span><span>Documents</span><span>Date</span><span>Status</span><span /></div>{recent.map((item) => <div className="exploration-row" key={item.id}><div className="website-cell"><span className="website-info"><strong>{item.domain}</strong><small>{item.start_url}</small></span></div><span className="table-number">{item.pages_discovered}</span><span className="table-number">{item.documents_discovered}</span><span className="table-date">{new Date(item.created_at).toLocaleDateString()}</span><span className={`status-pill ${item.status === 'complete' ? 'status-complete' : 'status-progress'}`}><i />{item.status}</span><button className="open-map-button" onClick={() => navigate(`/opportunities/${item.id}`)}>Opportunities <ArrowUpRight size={14} /></button></div>)}{recent.length===0&&<p className="sample-note"><CircleHelp size={14}/>No websites yet. Enter a URL above to begin.</p>}</div></section>
  </div>
}

function ComingSoon({ title }: { title: string }) {
  const location = useLocation()
  const isSettings = location.pathname === '/settings'
  return <section className="placeholder-page"><span className="placeholder-icon"><Settings2 size={20} /></span><span className="section-kicker">{isSettings ? 'YOUR WORKSPACE' : 'NOT FOUND'}</span><h1>{isSettings ? title : 'Page not found'}</h1><p>{isSettings ? 'This settings view is not wired to workspace preferences yet. Crawl and extraction limits are configured on the Explore website screen.' : `There is no WebMap view at ${location.pathname}.`}</p><button className="text-link" onClick={() => window.history.back()}>Go back <ArrowRight size={14} /></button></section>
}
export default App
