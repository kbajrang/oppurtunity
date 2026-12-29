import type { ExplorationConfig, ExplorationJob } from './types'
import { authHeaders } from '../../lib/auth'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'
interface ApiCrawl {
  id:string;start_url:string;domain:string;status:ExplorationJob['status'];stage:ExplorationJob['stage'];
  pages_discovered:number;documents_discovered:number;errors_count:number;last_error?:string|null;
  extracted_count:number;tables_discovered:number;interactive_discovered:number;embedded_discovered:number;
  extracted_pages?:number;
  options:Record<string,unknown>;activity:{id:number;kind:string;message:string;created_at:string}[]
}
function mapCrawl(crawl:ApiCrawl):ExplorationJob {
  const options=crawl.options as unknown as ExplorationConfig
  const progress=crawl.status==='complete'?100:options.maxPages ? Math.min(99,Math.round(crawl.pages_discovered/options.maxPages*100)) : 0
  const extractionProgress=crawl.status==='complete'?100:crawl.pages_discovered?Math.round((crawl.extracted_pages??0)/crawl.pages_discovered*100):0
  return {id:crawl.id,url:crawl.start_url,domain:crawl.domain,config:options,status:crawl.status,stage:crawl.stage,
    pagesDiscovered:crawl.pages_discovered,documentsDiscovered:crawl.documents_discovered,sectionsDiscovered:crawl.extracted_count,progress,
    extractedCount:crawl.extracted_count,tablesDiscovered:crawl.tables_discovered,interactiveSections:crawl.interactive_discovered,embeddedResources:crawl.embedded_discovered,extractedPages:crawl.extracted_pages??0,extractionProgress,
    errorsCount:crawl.errors_count,lastError:crawl.last_error??null,
    activity:crawl.activity.map(item=>({id:String(item.id),time:new Date(item.created_at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}),kind:(['info','page','link','document','section','error'].includes(item.kind)?item.kind:'info') as 'info'|'page'|'link'|'document'|'section'|'error',message:item.message}))}
}
async function request(path:string,init?:RequestInit):Promise<ApiCrawl>{
  let response:Response
  try{response=await fetch(`${API_BASE}${path}`,{...init,headers:{'Content-Type':'application/json',...authHeaders(),...init?.headers}})}
  catch{throw new Error('Can’t reach the WebMap API. Start the backend and try again.')}
  const body=await response.json().catch(()=>({detail:'The backend returned an unreadable response.'}))
  if(!response.ok)throw new Error(typeof body.detail==='string'?body.detail:`Request failed (${response.status}).`)
  return body as ApiCrawl
}
export const explorationApi={
  async create(url:string,config:ExplorationConfig){const body=await request('/crawls',{method:'POST',body:JSON.stringify({url,maxDepth:config.maxDepth,maxPages:config.maxPages,includeDocuments:config.includeDocuments,inspectJavaScript:config.inspectJavaScript,inspectInteractive:config.inspectInteractive,sameDomainOnly:config.sameDomainOnly,includeSubdomains:config.includeSubdomains,allowExternal:config.allowExternal,requestDelay:config.requestDelay,maxInteractionCount:config.maxInteractionCount,maxPageLoadTime:config.maxPageLoadTime,dynamicWaitTime:config.dynamicWaitTime,maxPageBytes:config.maxPageBytes,ocrEnabled:config.ocrEnabled,ocrLanguages:'eng',maxDocumentBytes:config.maxDocumentBytes})});return mapCrawl(body)},
  async get(id:string){return mapCrawl(await request(`/crawls/${encodeURIComponent(id)}`))},
  async action(id:string,action:'pause'|'resume'|'cancel'){return mapCrawl(await request(`/crawls/${encodeURIComponent(id)}/${action}`,{method:'POST'}))},
}

export interface CrawlPage { id:number;url:string;title:string|null;parent_url:string|null;depth:number;status_code:number|null;canonical_url:string|null;content_type:string|null;extracted_at:string|null;meta?:Record<string,unknown>|null }
export interface ContentRecord { id:number;page_id:number;parent_content_id:number|null;content_type:string;heading:string|null;content_text:string|null;data?:Record<string,unknown>|null;source_url:string;section_heading:string|null;dom_id:string|null;selector:string|null;source_anchor:string|null;original_link:string|null;extraction_method:string;extracted_at:string;page_url:string;page_title:string|null;page_meta?:Record<string,unknown>|null }
export async function getCrawl(id:string){return mapCrawl(await request(`/crawls/${encodeURIComponent(id)}`))}
export async function getPages(id:string,offset=0){return request(`/crawls/${encodeURIComponent(id)}/pages?limit=1000&offset=${offset}`) as unknown as Promise<{items:CrawlPage[];limit:number;offset:number}>}
export async function getContent(id:string,options:{limit?:number;offset?:number;content_type?:string;page_id?:number}={}){
 const query=new URLSearchParams();query.set('limit',String(options.limit??100));query.set('offset',String(options.offset??0));if(options.content_type)query.set('content_type',options.content_type);if(options.page_id!==undefined)query.set('page_id',String(options.page_id));
 return request(`/crawls/${encodeURIComponent(id)}/content?${query}`) as unknown as Promise<{items:ContentRecord[];limit:number;offset:number}>
}
export async function searchContent(id:string,q:string,offset=0){return request(`/crawls/${encodeURIComponent(id)}/search?q=${encodeURIComponent(q)}&limit=50&offset=${offset}`) as unknown as Promise<{items:ContentRecord[];query:string;limit:number;offset:number}>}
export interface ExtractionStatus { status:string; pages_total:number; pages_extracted:number; items_total:number; tables:number; interactive_sections:number; embedded_resources:number; types:Record<string,number> }
export async function getExtractionStatus(id:string){return request(`/crawls/${encodeURIComponent(id)}/extraction-status`) as unknown as Promise<ExtractionStatus>}
