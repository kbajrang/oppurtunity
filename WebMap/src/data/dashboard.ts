import type { LucideIcon } from 'lucide-react'
import { Building2, HeartHandshake, Sprout, Landmark, FlaskConical, GraduationCap } from 'lucide-react'

export type Category = { name: string; description: string; icon: LucideIcon; tone: string; tint: string }
export type Exploration = { name: string; url: string; pages: number; items: number; date: string; accent: string; initials: string; status: 'Complete' | 'In progress' }

export const categories: Category[] = [
  { name: 'Government', description: 'Public services & schemes', icon: Landmark, tone: '#557968', tint: '#edf4ef' },
  { name: 'Foundations', description: 'Grants & giving', icon: HeartHandshake, tone: '#aa754b', tint: '#faf2eb' },
  { name: 'NGOs', description: 'Mission-led organisations', icon: Sprout, tone: '#638773', tint: '#edf4ef' },
  { name: 'CSR organisations', description: 'Corporate impact', icon: Building2, tone: '#7771a4', tint: '#f0eff8' },
  { name: 'Research', description: 'Institutes & publications', icon: FlaskConical, tone: '#587c9c', tint: '#edf3f8' },
  { name: 'Education', description: 'Schools & universities', icon: GraduationCap, tone: '#a06d78', tint: '#f8eff1' },
]

// Illustrative dashboard examples only. This data is not a record of a real crawl.
export const explorations: Exploration[] = [
  { name: 'Ministry of Environment', url: 'moef.gov.in', pages: 248, items: 86, date: 'Today, 10:42 am', accent: '#47745d', initials: 'ME', status: 'Complete' },
  { name: 'Tata Trusts', url: 'tatatrusts.org', pages: 132, items: 54, date: 'Yesterday', accent: '#a87350', initials: 'TT', status: 'Complete' },
  { name: 'Ashoka University', url: 'ashoka.edu.in', pages: 86, items: 31, date: '12 Dec, 2026', accent: '#6776a1', initials: 'AU', status: 'In progress' },
]
