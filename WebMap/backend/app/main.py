from contextlib import asynccontextmanager
from uuid import uuid4
from urllib.parse import urlsplit
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pathlib import Path
import hashlib
import json
from fastapi.middleware.cors import CORSMiddleware
from backend.app.models.crawl import CrawlCreate
from backend.app.database.store import Store
from backend.app.config import document_storage_path
from backend.app.crawler.scheduler import CrawlScheduler
from backend.app.crawler.url_normalizer import normalize_url

store=Store()
scheduler=CrawlScheduler(store)

@asynccontextmanager
async def lifespan(app:FastAPI):
    store.init();yield

app=FastAPI(title='WebMap Crawler API',version='0.3.0',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:5173','http://127.0.0.1:5173'],allow_credentials=False,allow_methods=['GET','POST'],allow_headers=['*'])

def get_crawl_or_404(crawl_id):
    crawl=store.get_crawl(crawl_id)
    if not crawl:raise HTTPException(404,'Crawl not found')
    return crawl

@app.get('/api/health')
def health():return {'status':'ok','service':'webmap-crawler'}

@app.get('/api/crawls')
def recent_crawls(limit:int=Query(100,ge=1,le=500)):return {'items':store.recent_crawls(limit)}

@app.post('/api/crawls',status_code=202)
def create_crawl(payload:CrawlCreate):
    normalized=normalize_url(str(payload.url))
    if not normalized:raise HTTPException(422,'Only valid HTTP and HTTPS URLs are supported.')
    parts=urlsplit(normalized);domain=parts.hostname or ''
    options=payload.model_dump(exclude={'url'})
    crawl_id=str(uuid4());store.create_crawl(crawl_id,normalized,domain,options);scheduler.start(crawl_id)
    return get_crawl_or_404(crawl_id)

@app.get('/api/crawls/{crawl_id}')
def crawl_status(crawl_id:str):return get_crawl_or_404(crawl_id)

@app.post('/api/crawls/{crawl_id}/pause')
def pause(crawl_id:str):
    get_crawl_or_404(crawl_id);scheduler.pause(crawl_id);return get_crawl_or_404(crawl_id)
@app.post('/api/crawls/{crawl_id}/resume')
def resume(crawl_id:str):
    crawl=get_crawl_or_404(crawl_id)
    if crawl['status'] not in ('paused','queued'):raise HTTPException(409,'Only paused or queued crawls can resume.')
    scheduler.resume(crawl_id);return get_crawl_or_404(crawl_id)
@app.post('/api/crawls/{crawl_id}/cancel')
def cancel(crawl_id:str):
    crawl=get_crawl_or_404(crawl_id)
    if crawl['status'] in ('complete','cancelled','failed'):raise HTTPException(409,'Crawl is already finished.')
    scheduler.cancel(crawl_id);return get_crawl_or_404(crawl_id)
@app.get('/api/crawls/{crawl_id}/pages')
def pages(crawl_id:str,limit:int=Query(100,ge=1,le=1000),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id);return {'items':store.pages(crawl_id,limit,offset),'limit':limit,'offset':offset}
@app.get('/api/crawls/{crawl_id}/documents')
def documents(crawl_id:str,limit:int=Query(100,ge=1,le=1000),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id);return {'items':store.documents(crawl_id,limit,offset),'limit':limit,'offset':offset}

def get_document_or_404(document_id:int):
    with store.connect() as db:
        row=db.execute('SELECT d.*,m.title,m.author,m.creation_date,m.page_count,m.sheet_count,m.slide_count,m.metadata_json FROM documents d LEFT JOIN document_metadata m ON m.document_id=d.id WHERE d.id=?',(document_id,)).fetchone()
    if not row:raise HTTPException(404,'Document not found')
    item=dict(row)
    if item.get('metadata_json'):
        try:item['metadata']=json.loads(item.pop('metadata_json'))
        except json.JSONDecodeError:item['metadata']={}
    else:item['metadata']={}
    item.pop('storage_path',None)
    return item

@app.get('/api/documents/{document_id}')
def document_detail(document_id:int):return get_document_or_404(document_id)

@app.get('/api/documents/{document_id}/content')
def document_content(document_id:int,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0),q:Optional[str]=None):
    doc=get_document_or_404(document_id)
    content_id=doc.get('duplicate_of_id') or document_id
    with store.connect() as db:
        if q:
            terms=[x for x in __import__('re').findall(r'[\w@.+-]+',q) if x]
            if not terms:return {'items':[],'limit':limit,'offset':offset}
            match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms)
            rows=db.execute('SELECT c.*,d.filename,d.file_type,m.title AS document_title FROM document_search s JOIN document_content c ON c.id=CAST(s.content_id AS INTEGER) JOIN documents d ON d.id=c.document_id LEFT JOIN document_metadata m ON m.document_id=d.id WHERE document_search MATCH ? AND s.document_id=? ORDER BY bm25(document_search) LIMIT ? OFFSET ?',(match,content_id,limit,offset)).fetchall()
        else:rows=db.execute('SELECT c.*,d.filename,d.file_type,m.title AS document_title FROM document_content c JOIN documents d ON d.id=c.document_id LEFT JOIN document_metadata m ON m.document_id=d.id WHERE c.document_id=? ORDER BY COALESCE(c.page_number,c.slide_number,c.row_number),c.id LIMIT ? OFFSET ?',(content_id,limit,offset)).fetchall()
    items=[dict(row) for row in rows]
    for item in items:item['source_url']=doc['url'];item['document_url']=doc['url'];item['parent_page_url']=doc['source_page']
    return {'items':items,'limit':limit,'offset':offset}

@app.get('/api/documents/{document_id}/pages')
def document_pages(document_id:int,limit:int=Query(250,ge=1,le=1000),offset:int=Query(0,ge=0)):
    doc=get_document_or_404(document_id);document_id=doc.get('duplicate_of_id') or document_id
    with store.connect() as db:rows=db.execute('SELECT * FROM document_pages WHERE document_id=? ORDER BY page_number LIMIT ? OFFSET ?',(document_id,limit,offset)).fetchall()
    items=[dict(r) for r in rows]
    for item in items:item['document_url']=doc['url'];item['parent_page_url']=doc['source_page']
    return {'items':items,'limit':limit,'offset':offset}

@app.get('/api/documents/{document_id}/tables')
def document_tables(document_id:int,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    doc=get_document_or_404(document_id);document_id=doc.get('duplicate_of_id') or document_id
    with store.connect() as db:rows=db.execute('SELECT * FROM document_tables WHERE document_id=? ORDER BY COALESCE(page_number,slide_number),id LIMIT ? OFFSET ?',(document_id,limit,offset)).fetchall()
    items=[]
    for r in rows:
        item=dict(r)
        try:item['table']=json.loads(item.pop('table_json'))
        except json.JSONDecodeError:item['table']={}
        item['document_url']=doc['url'];item['parent_page_url']=doc['source_page'];items.append(item)
    return {'items':items,'limit':limit,'offset':offset}

@app.get('/api/documents/{document_id}/download')
def document_download(document_id:int,inline:bool=False):
    item=get_document_or_404(document_id)
    with store.connect() as db:row=db.execute('SELECT COALESCE(d.storage_path,original.storage_path) storage_path,COALESCE(d.sha256,original.sha256) sha256 FROM documents d LEFT JOIN documents original ON original.id=d.duplicate_of_id WHERE d.id=?',(document_id,)).fetchone()
    if not row or not row['storage_path']:raise HTTPException(404,'Verified local document is not available.')
    path=Path(row['storage_path']).resolve()
    storage_root=document_storage_path(store.path)
    if storage_root not in path.parents or not path.is_file():raise HTTPException(404,'Managed document file is unavailable.')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if digest!=row['sha256']:raise HTTPException(409,'Stored document integrity check failed.')
    return FileResponse(path,media_type=item.get('mime_type') or 'application/octet-stream',filename=item['filename'],content_disposition_type='inline' if inline else 'attachment')

@app.get('/api/crawls/{crawl_id}/document-extraction-status')
def document_extraction_status(crawl_id:str):
    get_crawl_or_404(crawl_id)
    with store.connect() as db:
        rows=db.execute('SELECT extraction_status,COUNT(*) n FROM documents WHERE crawl_id=? GROUP BY extraction_status',(crawl_id,)).fetchall()
        ocr=db.execute('SELECT COUNT(*) FROM ocr_results o JOIN documents d ON d.id=o.document_id WHERE d.crawl_id=?',(crawl_id,)).fetchone()[0]
    counts={r['extraction_status']:r['n'] for r in rows}
    return {'total':sum(counts.values()),'discovered':counts.get('discovered',0),'processing':counts.get('processing',0),'complete':counts.get('complete',0),'duplicate':counts.get('duplicate',0),'failed':counts.get('failed',0),'unsupported':counts.get('unsupported',0),'ocr_pages':ocr,'counts':counts}

@app.get('/api/crawls/{crawl_id}/documents/search')
def document_search(crawl_id:str,q:str=Query(min_length=1,max_length=200),limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    terms=[x for x in __import__('re').findall(r'[\w@.+-]+',q) if x]
    if not terms:return {'query':q,'items':[],'limit':limit,'offset':offset}
    match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms)
    try:
        with store.connect() as db:rows=db.execute('SELECT c.*,d.filename,d.url AS document_url,d.source_page,m.title AS document_title,bm25(document_search) rank FROM document_search s JOIN document_content c ON c.id=CAST(s.content_id AS INTEGER) JOIN documents d ON d.id=c.document_id LEFT JOIN document_metadata m ON m.document_id=d.id WHERE document_search MATCH ? AND s.crawl_id=? ORDER BY rank LIMIT ? OFFSET ?',(match,crawl_id,limit,offset)).fetchall()
    except Exception as exc:raise HTTPException(400,f'Invalid search query: {exc}')
    return {'query':q,'items':[dict(r) for r in rows],'limit':limit,'offset':offset}

@app.get('/api/crawls/{crawl_id}/content')
def content(crawl_id:str,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0),content_type:Optional[str]=None,page_id:Optional[int]=None):
    get_crawl_or_404(crawl_id)
    return {'items':store.content(crawl_id,limit,offset,content_type,page_id),'limit':limit,'offset':offset}

@app.get('/api/crawls/{crawl_id}/content/{content_id}')
def content_detail(crawl_id:str,content_id:int):
    get_crawl_or_404(crawl_id);item=store.content_item(crawl_id,content_id)
    if not item:raise HTTPException(404,'Content item not found')
    return item

@app.get('/api/crawls/{crawl_id}/tables')
def tables(crawl_id:str,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id);return {'items':store.content(crawl_id,limit,offset,'table'),'limit':limit,'offset':offset}

@app.get('/api/crawls/{crawl_id}/sections')
def sections(crawl_id:str,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    items=[]
    for kind in ('heading','accordion','tab','tab_panel'):
        items.extend(store.content(crawl_id,limit,offset,kind))
    items.sort(key=lambda item:item['id'])
    return {'items':items[offset:offset+limit],'limit':limit,'offset':offset}

@app.get('/api/crawls/{crawl_id}/extraction-status')
def extraction_status(crawl_id:str):
    get_crawl_or_404(crawl_id);return store.extraction_status(crawl_id)

@app.get('/api/crawls/{crawl_id}/page/{page_id}/content')
def page_content(crawl_id:str,page_id:int,limit:int=Query(250,ge=1,le=1000),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    with store.connect() as db:page=db.execute('SELECT id FROM pages WHERE crawl_id=? AND id=?',(crawl_id,page_id)).fetchone()
    if not page:raise HTTPException(404,'Page not found')
    return {'items':store.content(crawl_id,limit,offset,page_id=page_id),'limit':limit,'offset':offset}

@app.get('/api/crawls/{crawl_id}/search')
def search_content(crawl_id:str,q:str=Query(min_length=1,max_length=200),limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    try:items=store.search_content(crawl_id,q,limit,offset)
    except Exception as exc:raise HTTPException(400,f'Invalid search query: {exc}')
    return {'query':q,'items':items,'limit':limit,'offset':offset}

# Phase 6: deterministic discovery over already extracted content.
from fastapi import BackgroundTasks
from pydantic import BaseModel
from backend.app.discovery.engine import create_run, run_discovery

class OpportunityDiscoveryRequest(BaseModel):
    force_reprocess: bool = False

@app.post('/api/crawls/{crawl_id}/discover-opportunities', status_code=202)
def discover_opportunities(crawl_id: str, background: BackgroundTasks, payload: OpportunityDiscoveryRequest = OpportunityDiscoveryRequest()):
    get_crawl_or_404(crawl_id)
    run_id=create_run(store,crawl_id,payload.force_reprocess)
    if run_id is None: raise HTTPException(409,'Opportunity discovery is already running for this crawl.')
    background.add_task(run_discovery,store,crawl_id,run_id,payload.force_reprocess)
    return {'run_id':run_id,'crawl_id':crawl_id,'status':'running','force_reprocess':payload.force_reprocess}

@app.get('/api/crawls/{crawl_id}/opportunity-discovery-status')
def opportunity_discovery_status(crawl_id: str):
    get_crawl_or_404(crawl_id)
    with store.connect() as db:
        row=db.execute('SELECT * FROM opportunity_extraction_runs WHERE crawl_id=? ORDER BY id DESC LIMIT 1',(crawl_id,)).fetchone()
        counts=db.execute('SELECT COUNT(*) inputs FROM opportunity_discovery_inputs WHERE crawl_id=?',(crawl_id,)).fetchone()
        opportunities=db.execute('SELECT COUNT(*) FROM opportunities WHERE crawl_id=?',(crawl_id,)).fetchone()[0]
    return {**(dict(row) if row else {'status':'not_started','id':None,'total_inputs':0,'processed_inputs':0,'skipped_inputs':0,'candidates_found':0,'error_count':0}), 'opportunities':opportunities,'indexed_inputs':counts['inputs']}

def _opportunity_item(db,row):
    item=dict(row)
    try:item['required_documents']=json.loads(item.pop('required_documents_json') or '[]')
    except json.JSONDecodeError:item['required_documents']=[]
    try:item['matched_keywords']=json.loads(item.pop('matched_keywords_json') or '[]')
    except json.JSONDecodeError:item['matched_keywords']=[]
    try:item['rule_ids']=json.loads(item.pop('rule_ids_json') or '[]')
    except json.JSONDecodeError:item['rule_ids']=[]
    item['source_count']=db.execute('SELECT COUNT(*) FROM opportunity_sources WHERE opportunity_id=?',(item['id'],)).fetchone()[0]
    return item

def _opportunity_filters(crawl_id=None,category=None,organisation=None,status=None,deadline_after=None,deadline_before=None,min_funding=None,max_funding=None,source_website=None,geographic_coverage=None,keyword=None,document_type=None):
    clauses=[];params=[]
    if crawl_id is not None:clauses.append('o.crawl_id=?');params.append(crawl_id)
    if category:clauses.append('o.category=?');params.append(category)
    if organisation:clauses.append('o.organisation LIKE ?');params.append('%'+organisation+'%')
    if status:clauses.append('o.status=?');params.append(status)
    if deadline_after:clauses.append('o.deadline_date>=?');params.append(deadline_after)
    if deadline_before:clauses.append('o.deadline_date<=?');params.append(deadline_before)
    if min_funding is not None:clauses.append('COALESCE(o.funding_amount_max_value,o.funding_amount_value)>=?');params.append(min_funding)
    if max_funding is not None:clauses.append('o.funding_amount_value<=?');params.append(max_funding)
    if geographic_coverage:clauses.append('o.geographic_coverage LIKE ?');params.append('%'+geographic_coverage+'%')
    if source_website:clauses.append('EXISTS(SELECT 1 FROM opportunity_sources s WHERE s.opportunity_id=o.id AND s.source_url LIKE ?)');params.append('%'+source_website+'%')
    if document_type:clauses.append('EXISTS(SELECT 1 FROM opportunity_sources s WHERE s.opportunity_id=o.id AND s.document_type=?)');params.append(document_type)
    if keyword:clauses.append('(o.title LIKE ? OR o.description LIKE ? OR o.eligibility LIKE ? OR o.application_process LIKE ?)');params.extend(['%'+keyword+'%']*4)
    return (' WHERE '+' AND '.join(clauses) if clauses else ''),params

def _list_opportunities(crawl_id=None,category=None,organisation=None,status=None,deadline_after=None,deadline_before=None,min_funding=None,max_funding=None,source_website=None,geographic_coverage=None,keyword=None,document_type=None,limit=50,offset=0,sort='recent'):
    where,params=_opportunity_filters(crawl_id,category,organisation,status,deadline_after,deadline_before,min_funding,max_funding,source_website,geographic_coverage,keyword,document_type)
    ordering={'recent':'o.last_discovered_at DESC','deadline':'CASE WHEN o.deadline_date IS NULL THEN 1 ELSE 0 END,o.deadline_date','confidence':'o.confidence DESC','funding':'o.funding_amount_value DESC'}.get(sort,'o.last_discovered_at DESC')
    with store.connect() as db:
        total=db.execute('SELECT COUNT(*) FROM opportunities o'+where,params).fetchone()[0]
        rows=db.execute('SELECT o.* FROM opportunities o'+where+f' ORDER BY {ordering} LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
        items=[_opportunity_item(db,row) for row in rows]
    return {'items':items,'total':total,'limit':limit,'offset':offset,'sort':sort}

@app.get('/api/crawls/{crawl_id}/opportunities')
def crawl_opportunities(crawl_id:str,category:Optional[str]=None,organisation:Optional[str]=None,status:Optional[str]=None,deadline_after:Optional[str]=None,deadline_before:Optional[str]=None,min_funding:Optional[float]=None,max_funding:Optional[float]=None,source_website:Optional[str]=None,geographic_coverage:Optional[str]=None,keyword:Optional[str]=None,document_type:Optional[str]=None,limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0),sort:str='recent'):
    get_crawl_or_404(crawl_id)
    return _list_opportunities(crawl_id,category,organisation,status,deadline_after,deadline_before,min_funding,max_funding,source_website,geographic_coverage,keyword,document_type,limit,offset,sort)

@app.get('/api/opportunities/search')
def search_opportunities(q:str=Query(min_length=1,max_length=200),crawl_id:Optional[str]=None,category:Optional[str]=None,organisation:Optional[str]=None,status:Optional[str]=None,deadline_after:Optional[str]=None,deadline_before:Optional[str]=None,min_funding:Optional[float]=None,max_funding:Optional[float]=None,source_website:Optional[str]=None,geographic_coverage:Optional[str]=None,document_type:Optional[str]=None,limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0)):
    terms=[x for x in __import__('re').findall(r'[\w@.+-]+',q) if x]
    if not terms:return {'query':q,'items':[],'total':0,'limit':limit,'offset':offset}
    match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms)
    where,filters=_opportunity_filters(crawl_id,category,organisation,status,deadline_after,deadline_before,min_funding,max_funding,source_website,geographic_coverage,None,document_type)
    where=(where+' AND ' if where else ' WHERE ')+'o.id IN (SELECT CAST(opportunity_id AS INTEGER) FROM opportunity_search WHERE opportunity_search MATCH ?)'
    params=(*filters,match)
    try:
        with store.connect() as db:
            total=db.execute('SELECT COUNT(*) FROM opportunities o'+where,params).fetchone()[0]
            rows=db.execute('SELECT o.* FROM opportunities o'+where+' ORDER BY o.last_discovered_at DESC LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
            items=[_opportunity_item(db,row) for row in rows]
    except Exception as exc:raise HTTPException(400,f'Invalid search query: {exc}')
    return {'query':q,'items':items,'total':total,'limit':limit,'offset':offset}

@app.get('/api/opportunities/categories')
def opportunity_categories(crawl_id:Optional[str]=None):
    from backend.app.discovery.engine import ensure_registry
    ensure_registry(store)
    with store.connect() as db:
        rows=db.execute('SELECT c.category_id,c.label,c.description,COUNT(o.id) count FROM opportunity_categories c LEFT JOIN opportunities o ON o.category=c.category_id'+(' AND o.crawl_id=?' if crawl_id else '')+' GROUP BY c.category_id ORDER BY c.label',(crawl_id,) if crawl_id else ()).fetchall()
    return {'items':[dict(row) for row in rows]}

@app.get('/api/opportunities/statistics')
def opportunity_statistics(crawl_id:Optional[str]=None):
    where=' WHERE crawl_id=?' if crawl_id else '';params=(crawl_id,) if crawl_id else ()
    with store.connect() as db:
        total=db.execute('SELECT COUNT(*) FROM opportunities'+where,params).fetchone()[0]
        statuses={r['status']:r['n'] for r in db.execute('SELECT status,COUNT(*) n FROM opportunities'+where+' GROUP BY status',params).fetchall()}
        cats=db.execute('SELECT COUNT(DISTINCT category) FROM opportunities'+where,params).fetchone()[0]
    return {'total':total,'open':statuses.get('Open',0),'upcoming':statuses.get('Upcoming',0),'closed':statuses.get('Closed',0),'needs_verification':statuses.get('Needs verification',0),'categories':cats,'statuses':statuses}

@app.get('/api/opportunities/{opportunity_id}/evidence')
def opportunity_evidence(opportunity_id:int,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    with store.connect() as db:
        exists=db.execute('SELECT id FROM opportunities WHERE id=?',(opportunity_id,)).fetchone()
        if not exists:raise HTTPException(404,'Opportunity not found')
        rows=db.execute('SELECT e.*,s.source_url,s.parent_page_url,s.source_title,s.source_location,s.section_heading,s.document_type FROM opportunity_evidence e JOIN opportunity_sources s ON s.id=e.source_id WHERE e.opportunity_id=? ORDER BY e.id LIMIT ? OFFSET ?',(opportunity_id,limit,offset)).fetchall()
        total=db.execute('SELECT COUNT(*) FROM opportunity_evidence WHERE opportunity_id=?',(opportunity_id,)).fetchone()[0]
    return {'items':[dict(r) for r in rows],'total':total,'limit':limit,'offset':offset}

@app.get('/api/opportunities/{opportunity_id}/sources')
def opportunity_sources(opportunity_id:int,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    with store.connect() as db:
        if not db.execute('SELECT id FROM opportunities WHERE id=?',(opportunity_id,)).fetchone():raise HTTPException(404,'Opportunity not found')
        rows=db.execute('SELECT * FROM opportunity_sources WHERE opportunity_id=? ORDER BY id LIMIT ? OFFSET ?',(opportunity_id,limit,offset)).fetchall()
        total=db.execute('SELECT COUNT(*) FROM opportunity_sources WHERE opportunity_id=?',(opportunity_id,)).fetchone()[0]
    return {'items':[dict(r) for r in rows],'total':total,'limit':limit,'offset':offset}

@app.get('/api/opportunities/{opportunity_id}')
def opportunity_detail(opportunity_id:int):
    with store.connect() as db:
        row=db.execute('SELECT * FROM opportunities WHERE id=?',(opportunity_id,)).fetchone()
        if not row:raise HTTPException(404,'Opportunity not found')
        item=_opportunity_item(db,row)
        item['sources']=[dict(r) for r in db.execute('SELECT * FROM opportunity_sources WHERE opportunity_id=? ORDER BY id',(opportunity_id,)).fetchall()]
        item['status_history']=[dict(r) for r in db.execute('SELECT * FROM opportunity_status_history WHERE opportunity_id=? ORDER BY id',(opportunity_id,)).fetchall()]
    return item

# Phase 7: deterministic Website Intelligence Map and provenance-backed graph.
from backend.app.graph.graph_builder import GraphBuilder, get_nodes as get_graph_nodes, get_edges as get_graph_edges, node_query as get_graph_node, neighborhood as get_graph_neighborhood, initial_graph

_graph_builder=GraphBuilder(store)

@app.post('/api/crawls/{crawl_id}/graph/rebuild',status_code=202)
def rebuild_graph(crawl_id:str,background:BackgroundTasks):
    get_crawl_or_404(crawl_id)
    run_id=_graph_builder.create_run(crawl_id)
    if run_id is None:raise HTTPException(409,'A website map rebuild is already running for this crawl.')
    background.add_task(_graph_builder.rebuild,crawl_id,run_id)
    return {'crawl_id':crawl_id,'run_id':run_id,'status':'running'}

@app.get('/api/crawls/{crawl_id}/graph/status')
def graph_status(crawl_id:str):
    get_crawl_or_404(crawl_id)
    with store.connect() as db:
        run=db.execute('SELECT * FROM graph_generation_runs WHERE crawl_id=? ORDER BY id DESC LIMIT 1',(crawl_id,)).fetchone()
        counts=db.execute('SELECT COUNT(*) nodes FROM graph_nodes WHERE crawl_id=?',(crawl_id,)).fetchone()
        edges=db.execute('SELECT COUNT(*) edges FROM graph_edges WHERE crawl_id=?',(crawl_id,)).fetchone()
    return {**(dict(run) if run else {'status':'not_built','id':None,'node_count':0,'edge_count':0}), 'current_node_count':counts['nodes'],'current_edge_count':edges['edges']}

@app.get('/api/crawls/{crawl_id}/graph')
def crawl_graph(crawl_id:str,view:str='hierarchy',limit:int=Query(150,ge=1,le=500),node_type:Optional[str]=None,edge_type:Optional[str]=None):
    get_crawl_or_404(crawl_id)
    if view not in ('hierarchy','relationships','opportunities'):raise HTTPException(422,'View must be hierarchy, relationships, or opportunities.')
    graph=initial_graph(store,crawl_id,view,limit,node_type,edge_type)
    graph['status']=graph_status(crawl_id)['status']
    return graph

@app.get('/api/crawls/{crawl_id}/graph/nodes')
def graph_nodes(crawl_id:str,node_type:Optional[str]=None,parent_id:Optional[str]=None,q:Optional[str]=Query(None,max_length=200),limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    return get_graph_nodes(store,crawl_id,node_type,parent_id,q,limit,offset)

@app.get('/api/crawls/{crawl_id}/graph/edges')
def graph_edges(crawl_id:str,edge_type:Optional[str]=None,node_id:Optional[str]=None,limit:int=Query(300,ge=1,le=1000),offset:int=Query(0,ge=0)):
    get_crawl_or_404(crawl_id)
    return get_graph_edges(store,crawl_id,edge_type,node_id,limit,offset)

@app.get('/api/crawls/{crawl_id}/graph/node/{node_id}')
def graph_node_detail(crawl_id:str,node_id:str):
    get_crawl_or_404(crawl_id);item=get_graph_node(store,crawl_id,node_id)
    if not item:raise HTTPException(404,'Graph node not found.')
    related=get_graph_edges(store,crawl_id,node_id=node_id,limit=100)['items']
    item['relationships']=related
    return item

@app.get('/api/crawls/{crawl_id}/graph/neighborhood/{node_id}')
def graph_neighborhood(crawl_id:str,node_id:str,depth:int=Query(1,ge=1,le=4),node_type:Optional[str]=None,edge_type:Optional[str]=None,limit:int=Query(200,ge=1,le=500)):
    get_crawl_or_404(crawl_id);result=get_graph_neighborhood(store,crawl_id,node_id,depth,node_type,edge_type,limit)
    if result is None:raise HTTPException(404,'Graph node not found.')
    return result

@app.get('/api/crawls/{crawl_id}/graph/statistics')
def graph_statistics(crawl_id:str):
    get_crawl_or_404(crawl_id)
    with store.connect() as db:
        node_rows=db.execute('SELECT node_type,COUNT(*) count FROM graph_nodes WHERE crawl_id=? GROUP BY node_type ORDER BY node_type',(crawl_id,)).fetchall()
        edge_rows=db.execute('SELECT edge_type,COUNT(*) count FROM graph_edges WHERE crawl_id=? GROUP BY edge_type ORDER BY edge_type',(crawl_id,)).fetchall()
        run=db.execute('SELECT id,status,started_at,finished_at,node_count,edge_count FROM graph_generation_runs WHERE crawl_id=? ORDER BY id DESC LIMIT 1',(crawl_id,)).fetchone()
    return {'crawl_id':crawl_id,'node_count':sum(r['count'] for r in node_rows),'edge_count':sum(r['count'] for r in edge_rows),'nodes':{r['node_type']:r['count'] for r in node_rows},'edges':{r['edge_type']:r['count'] for r in edge_rows},'last_run':dict(run) if run else None}
