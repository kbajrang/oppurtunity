import { lazy, Suspense, useEffect, useMemo, useState, type CSSProperties, type FormEvent } from 'react'
import { Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ArrowDown, ArrowRight, ArrowUpRight, CircleHelp, Clock3, FileText, Globe2, HeartHandshake, Layers3, Link2, Settings2, Sparkles, Sprout, Table2, X } from 'lucide-react'
import Sidebar from './components/Sidebar'
import Topbar from './components/Topbar'
import StatCard from './components/StatCard'
import { categories } from './data/dashboard'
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

function App() {
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const title = useMemo(() => location.pathname.startsWith('/opportunities') ? 'Discover opportunities' : location.pathname.startsWith('/maps') ? 'Website maps' : location.pathname.startsWith('/research')?'Research workspace':({ '/': 'Overview', '/explore': 'Explore website', '/maps': 'Website maps', '/opportunities': 'Discover opportunities', '/documents': 'Extracted documents', '/search': 'Search everything', '/settings': 'Settings' }[location.pathname] ?? 'Overview'), [location.pathname])
  return <div className="app-shell"><Sidebar /><div className={`mobile-overlay${mobileOpen ? ' visible' : ''}`} onClick={() => setMobileOpen(false)} /><div className={`mobile-sidebar${mobileOpen ? ' open' : ''}`}><button className="mobile-close icon-button" onClick={() => setMobileOpen(false)} aria-label="Close navigation"><X size={19} /></button><Sidebar /></div><main className="main-shell"><Topbar onMenu={() => setMobileOpen(true)} title={title} /><div className="page-wrap"><Routes><Route path="/" element={<Dashboard />} /><Route path="/explore" element={<ExplorationWorkspace />} /><Route path="/content/:crawlId" element={<ContentExplorer />} /><Route path="/documents" element={<DocumentsExplorer />} /><Route path="/documents/:crawlId" element={<DocumentsExplorer />} /><Route path="/opportunities" element={<OpportunityExplorer />} /><Route path="/opportunities/:crawlId" element={<OpportunityExplorer />} /><Route path="/research" element={<ResearchWorkspace />} /><Route path="/research/map" element={<Suspense fallback={<div className="map-empty">Loading combined research map…</div>}><CombinedResearchMap /></Suspense>} /><Route path="/search" element={<SearchEverything />} /><Route path="/maps" element={<Suspense fallback={<div className="map-empty">Loading website maps…</div>}><WebsiteMaps /></Suspense>} /><Route path="/maps/:crawlId" element={<Suspense fallback={<div className="map-empty">Loading website map…</div>}><WebsiteMaps /></Suspense>} /><Route path="*" element={<ComingSoon title={title} />} /></Routes><footer className="page-footer"><span>Made for the curious.</span><span>WebMap <i>·</i> Your research workspace</span></footer></div></main></div>
}

function Dashboard() {
  const [url, setUrl] = useState('')
  const [notice, setNotice] = useState('')
  const [recent,setRecent]=useState<{id:string;domain:string;start_url:string;status:string;pages_discovered:number;documents_discovered:number;extracted_count:number;created_at:string}[]>([])
  const [stats,setStats]=useState({websites:0,pages:0,documents:0,opportunities:0})
  const navigate = useNavigate()
  useEffect(()=>{let active=true;const api=import.meta.env.VITE_API_BASE_URL??'/api';Promise.all([fetch(`${api}/crawls?limit=8`,{}).then(r=>r.json()),fetch(`${api}/statistics`,{}).then(r=>r.json())]).then(([crawls,actual])=>{if(!active)return;setRecent(crawls.items??[]);setStats(actual)}).catch(()=>{});return()=>{active=false}},[])
  const today = new Intl.DateTimeFormat('en-US', { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date())
  function handleExplore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = url.trim()
    if (!value) { setNotice('Enter a website address to get started.'); return }
    const result = validateWebsiteUrl(value)
    if (!result.ok) { setNotice(result.error); return }
    navigate('/explore', { state: { url: result.url, config: defaultExplorationConfig } })
  }
  function trySample() { setUrl('https://www.un.org'); setNotice('Sample address added. Choose Explore website to continue.') }
  return <div className="dashboard">
    <section className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-dot" /> YOUR RESEARCH WORKSPACE</div><h1>Your research, in one place <span className="wave">✳</span></h1><p className="welcome-copy">A clearer view of the information hiding in plain sight.</p></div><div className="welcome-date"><Clock3 size={14} /> {today}</div></section>
    <section className="hero-card"><div className="hero-content"><div className="hero-label"><span className="hero-label-icon"><Sparkles size={13} /></span> GO A LITTLE DEEPER</div><h2>Every website has<br /><span>more to reveal.</span></h2><p>Map the pages, documents, and details that make a website worth exploring.</p><form className="url-form" onSubmit={handleExplore}><Globe2 size={18} className="url-icon" /><input aria-label="Website URL" value={url} onChange={(e) => { setUrl(e.target.value); setNotice('') }} placeholder="Enter a website URL (https://example.org)" /><button type="submit">Explore website <ArrowRight size={16} /></button></form><div className="hero-under"><span><span className="local-dot" /> Shared public workspace · Runs on your terms</span><button type="button" onClick={trySample}><Sparkles size={13} /> Try a sample website</button></div>{notice && <div className="form-notice" role="status"><CircleHelp size={14} />{notice}</div>}</div><div className="hero-art" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="orbit orbit-three" /><div className="orbit-center"><Globe2 size={32} strokeWidth={1.4} /></div><span className="orbit-node node-one"><FileText size={15} /></span><span className="orbit-node node-two"><Link2 size={14} /></span><span className="orbit-node node-three"><Table2 size={14} /></span><span className="orbit-node node-four"><Sprout size={14} /></span><span className="orbit-node node-five"><Layers3 size={14} /></span><span className="orbit-spark spark-one">✳</span><span className="orbit-spark spark-two">✳</span></div><div className="hero-bottom"><span><span className="bottom-pip" /> A map of the web, made for you</span><span>EXPLORE WITH CURIOSITY <ArrowDown size={12} /></span></div></section>
    <section className="stats-grid" aria-label="Workspace statistics"><StatCard label="Websites explored" value={String(stats.websites)} note="Stored crawl records" icon={Globe2} tone="#56806a" tint="#eaf2ec" /><StatCard label="Pages discovered" value={String(stats.pages)} note="Stored page records" icon={Layers3} tone="#7188a4" tint="#edf1f6" /><StatCard label="Documents found" value={String(stats.documents)} note="Stored document records" icon={FileText} tone="#a78157" tint="#f6f0e8" /><StatCard label="Opportunities" value={String(stats.opportunities)} note="Stored discovery records" icon={HeartHandshake} tone="#99768e" tint="#f4eef3" /></section>
    <section className="discovery-section"><div className="section-heading"><div><span className="section-kicker">A PLACE TO BEGIN</span><h2>What are you curious about?</h2><p>Pick a corner of the web to start exploring.</p></div><button className="text-link" onClick={() => navigate('/explore')}>Explore all <ArrowRight size={14} /></button></div><div className="category-grid">{categories.map(({ name, description, icon: Icon, tone, tint }, i) => <button key={name} className="category-card" onClick={() => { setUrl(''); navigate('/explore', { state: { category: name } }) }}><span className="category-icon" style={{ color: tone, background: tint }}><Icon size={18} strokeWidth={1.8} /></span><span className="category-copy"><strong>{name}</strong><small>{description}</small></span><span className="category-arrow"><ArrowUpRight size={15} /></span><span className={`category-index index-${i + 1}`}>0{i + 1}</span></button>)}</div></section>
    <section className="recent-section"><div className="recent-heading"><div><span className="section-kicker">BACK TO YOUR RESEARCH</span><h2>Recent explorations</h2></div><button className="view-all" onClick={() => navigate('/research')}>Research workspace <ArrowRight size={14} /></button></div><div className="exploration-table"><div className="table-header"><span>WEBSITE</span><span>PAGES</span><span>DOCUMENTS</span><span>LAST EXPLORED</span><span>STATUS</span><span /></div>{recent.map((item) => <div className="exploration-row" key={item.id}><div className="website-cell"><span className="website-avatar" style={{ '--avatar': '#688775' } as CSSProperties}>{item.domain.slice(0,1).toUpperCase()}</span><span className="website-info"><strong>{item.domain}</strong><small>{item.start_url}</small></span></div><span className="table-number">{item.pages_discovered}</span><span className="table-number"><span className="item-icon"><FileText size={13} /></span>{item.documents_discovered}</span><span className="table-date"><Clock3 size={13} />{new Date(item.created_at).toLocaleDateString()}</span><span className={`status-pill ${item.status === 'complete' ? 'status-complete' : 'status-progress'}`}><i />{item.status}</span><button className="open-map-button" onClick={() => navigate(`/maps/${item.id}`)}>Open map <ArrowUpRight size={13} /></button></div>)}{recent.length===0&&<p className="sample-note"><CircleHelp size={13}/>No crawls are stored yet. Enter a website above to begin.</p>}</div><button className="view-all" onClick={() => navigate('/research')}>Open research workspace <ArrowRight size={14} /></button></section>
  </div>
}

function ComingSoon({ title }: { title: string }) {
  return <section className="placeholder-page"><span className="placeholder-icon"><Settings2 size={20} /></span><span className="section-kicker">YOUR WORKSPACE</span><h1>{title}</h1><p>This settings view is not connected to account preferences yet.</p><button className="text-link" onClick={() => window.history.back()}>Go back <ArrowRight size={14} /></button></section>
}
export default App
