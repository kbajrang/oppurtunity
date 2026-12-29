export interface ExplorationConfig {
  maxDepth: number
  maxPages: number
  includeDocuments: boolean
  inspectJavaScript: boolean
  inspectInteractive: boolean
  sameDomainOnly: boolean
  includeSubdomains: boolean
  allowExternal: boolean
  maxInteractionCount: number
  maxPageLoadTime: number
  dynamicWaitTime: number
  maxPageBytes: number
  ocrEnabled: boolean
  maxDocumentBytes: number
  requestDelay: number
}
export type ExplorationStatus = 'ready' | 'queued' | 'running' | 'paused' | 'cancelled' | 'complete' | 'failed'
export type ExplorationStage = 'discovery' | 'crawling' | 'interactive' | 'extraction' | 'documents' | 'map' | 'complete' | 'error' | 'cancelled'
export interface ActivityEntry { id: string; time: string; kind: 'info' | 'page' | 'link' | 'document' | 'section' | 'error'; message: string }
export interface ExplorationJob {
  id: string; url: string; domain: string; config: ExplorationConfig; status: ExplorationStatus; stage: ExplorationStage
  pagesDiscovered: number; documentsDiscovered: number; sectionsDiscovered: number; progress: number; activity: ActivityEntry[]; errorsCount?: number; lastError?: string | null
  extractedCount: number; tablesDiscovered: number; interactiveSections: number; embeddedResources: number; extractedPages: number; extractionProgress: number
}
export const defaultExplorationConfig: ExplorationConfig = { maxDepth: 3, maxPages: 100, includeDocuments: true, inspectJavaScript: true, inspectInteractive: true, sameDomainOnly: true, includeSubdomains: false, allowExternal: false, maxInteractionCount: 20, maxPageLoadTime: 12, dynamicWaitTime: 1.5, maxPageBytes: 2_000_000, ocrEnabled: false, maxDocumentBytes: 25_000_000, requestDelay: 1.0 }
export const stages: { id: ExplorationStage; label: string }[] = [
  { id: 'discovery', label: 'Website discovery' }, { id: 'crawling', label: 'Internal page crawling' },
  { id: 'interactive', label: 'Interactive content inspection' }, { id: 'extraction', label: 'Structured content extraction' },
  { id: 'documents', label: 'Document processing' }, { id: 'map', label: 'Website map preparation' },
]
