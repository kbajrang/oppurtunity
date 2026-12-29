import type { LucideIcon } from 'lucide-react'
export default function StatCard({ label, value, note, icon: Icon, tone, tint }: { label: string; value: string; note: string; icon: LucideIcon; tone: string; tint: string }) {
  return <article className="stat-card"><span className="stat-icon" style={{ color: tone, background: tint }}><Icon size={17} strokeWidth={1.9} /></span><span className="stat-label">{label}</span><strong className="stat-value">{value}</strong><span className="stat-note">{note}</span></article>
}
