from contextlib import asynccontextmanager
from uuid import uuid4
from urllib.parse import urlsplit
from typing import Optional
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pathlib import Path
import hashlib
import hmac
import json
from fastapi.middleware.cors import CORSMiddleware
from backend.app.models.crawl import CrawlCreate
from backend.app.database.store import Store
from backend.app.config import document_storage_path
from backend.app.crawler.scheduler import CrawlScheduler
from backend.app.crawler.url_normalizer import normalize_url
from backend.app.auth import COOKIE_NAME, issue_session, password_hash, read_session, verify_password
import csv
import io
import os
import re
import time

store=Store()
scheduler=CrawlScheduler(store)

@asynccontextmanager
async def lifespan(app:FastAPI):
    store.init()
    if os.getenv('WEBMAP_ENV','development').lower()=='production':
        if os.getenv('WEBMAP_AUTH_REQUIRED','false').lower()!='true':raise RuntimeError('Production requires WEBMAP_AUTH_REQUIRED=true.')
        if len(os.getenv('WEBMAP_AUTH_SECRET',''))<32:raise RuntimeError('Production requires a WEBMAP_AUTH_SECRET of at least 32 characters.')
        admin_password=os.getenv('WEBMAP_ADMIN_PASSWORD','')
        if not os.getenv('WEBMAP_ADMIN_USERNAME','').strip() or len(admin_password)<12 or admin_password=='Admin123':raise RuntimeError('Production requires a unique WEBMAP_ADMIN_USERNAME and a WEBMAP_ADMIN_PASSWORD of at least 12 characters; the local default is not allowed.')
        if os.getenv('WEBMAP_COOKIE_SECURE','false').lower()!='true':raise RuntimeError('Production requires WEBMAP_COOKIE_SECURE=true.')
        if 'WEBMAP_CORS_ORIGINS' not in os.environ or not _origins:raise RuntimeError('Production requires an explicit WEBMAP_CORS_ORIGINS list.')
        if os.getenv('WEBMAP_COOKIE_SAMESITE','lax').lower()!='none':raise RuntimeError('Production requires WEBMAP_COOKIE_SAMESITE=none for the separated frontend and API origins.')
    _ensure_admin_account()
    yield

app=FastAPI(title='WebMap Crawler API',version='0.3.0',lifespan=lifespan)
_origins=[x.strip() for x in os.getenv('WEBMAP_CORS_ORIGINS','http://localhost:5173,http://127.0.0.1:5173').split(',') if x.strip()]
app.add_middleware(CORSMiddleware,allow_origins=_origins,allow_credentials=True,allow_methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'],allow_headers=['Content-Type'])
_auth_required=os.getenv('WEBMAP_AUTH_REQUIRED','false').lower()=='true'
_auth_attempts={}

def _user_id(request:Request):
    return read_session(request.cookies.get(COOKIE_NAME)) if request else None

def _ensure_admin_account():
    username=os.getenv('WEBMAP_ADMIN_USERNAME','Admin').strip()
    password=os.getenv('WEBMAP_ADMIN_PASSWORD','Admin123')
    if not username or not password:return
    now=datetime.now(timezone.utc).isoformat()
    with store.connect() as db:
        db.execute('INSERT INTO users(email,password_hash,created_at) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash',("admin@webmap.local",password_hash(password),now))
        if _auth_required and os.getenv('WEBMAP_ENV','development').lower()!='production':
            admin=db.execute('SELECT id FROM users WHERE email=?',('admin@webmap.local',)).fetchone()
            db.execute('UPDATE crawls SET owner_user_id=? WHERE owner_user_id IS NULL',(admin['id'],))

def _owned_crawl(crawl_id, user_id):
    with store.connect() as db:row=db.execute('SELECT owner_user_id FROM crawls WHERE id=?',(crawl_id,)).fetchone()
    return bool(row and (not _auth_required or row['owner_user_id']==user_id))

@app.middleware('http')
async def protect_private_resources(request:Request,call_next):
    path=request.url.path
    if request.method=='OPTIONS' or not path.startswith('/api/') or path in ('/api/health','/api/auth/register','/api/auth/login','/api/auth/logout','/api/auth/me'):
        return await call_next(request)
    uid=_user_id(request)
    if _auth_required and not uid:
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail':'Sign in to access this resource.'},status_code=401)
    if _auth_required:
        match=re.match(r'^/api/crawls/([^/]+)',path)
        if match and not _owned_crawl(match.group(1),uid):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Resource not found.'},status_code=404)
        match=re.match(r'^/api/documents/(\d+)',path)
        if match:
            with store.connect() as db:row=db.execute('SELECT c.owner_user_id FROM documents d JOIN crawls c ON c.id=d.crawl_id WHERE d.id=?',(int(match.group(1)),)).fetchone()
            if not row or row['owner_user_id']!=uid:
                from fastapi.responses import JSONResponse
                return JSONResponse({'detail':'Resource not found.'},status_code=404)
        match=re.match(r'^/api/opportunities/(\d+)',path)
        if match:
            with store.connect() as db:row=db.execute('SELECT c.owner_user_id FROM opportunities o JOIN crawls c ON c.id=o.crawl_id WHERE o.id=?',(int(match.group(1)),)).fetchone()
            if not row or row['owner_user_id']!=uid:
                from fastapi.responses import JSONResponse
                return JSONResponse({'detail':'Resource not found.'},status_code=404)
    request.state.user_id=uid
    return await call_next(request)

def get_crawl_or_404(crawl_id):
    crawl=store.get_crawl(crawl_id)
    if not crawl:raise HTTPException(404,'Crawl not found')
    return crawl

@app.get('/api/health')
def health():return {'status':'ok','service':'webmap-crawler'}

@app.post('/api/auth/register',status_code=201)
def register(payload:dict,request:Request,response:Response):
    email=str(payload.get('email','')).strip().lower();password=str(payload.get('password',''))
    if len(email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):raise HTTPException(422,'Enter a valid email address.')
    if not 12<=len(password)<=128:raise HTTPException(422,'Password must be 12 to 128 characters long.')
    now=time.time();ip=request.client.host if request.client else 'unknown';attempts=[t for t in _auth_attempts.get(ip,[]) if now-t<60]
    if len(attempts)>=10:raise HTTPException(429,'Too many account attempts. Try again shortly.')
    attempts.append(now);_auth_attempts[ip]=attempts
    try:
        with store.connect() as db:
            cur=db.execute('INSERT INTO users(email,password_hash,created_at) VALUES(?,?,?)',(email,password_hash(password),datetime.now(timezone.utc).isoformat()));uid=cur.lastrowid
    except Exception as exc:
        if 'UNIQUE' in str(exc).upper():raise HTTPException(409,'An account with that email already exists.')
        raise
    response.set_cookie(COOKIE_NAME,issue_session(uid),httponly=True,secure=os.getenv('WEBMAP_COOKIE_SECURE','false').lower()=='true',samesite=os.getenv('WEBMAP_COOKIE_SAMESITE','lax'),max_age=43200,path='/')
    return {'id':uid,'email':email}

@app.post('/api/auth/login')
def login(payload:dict,request:Request,response:Response):
    username=str(payload.get('username','')).strip();email=str(payload.get('email','')).strip().lower();password=str(payload.get('password',''))
    now=time.time();ip=request.client.host if request.client else 'unknown';attempts=[t for t in _auth_attempts.get(ip,[]) if now-t<60]
    if len(attempts)>=10:raise HTTPException(429,'Too many sign-in attempts. Try again shortly.')
    attempts.append(now);_auth_attempts[ip]=attempts
    if username:
        configured_username=os.getenv('WEBMAP_ADMIN_USERNAME','Admin').strip()
        valid_username=bool(configured_username) and hmac.compare_digest(username.casefold(),configured_username.casefold())
        with store.connect() as db:row=db.execute('SELECT id,email,password_hash FROM users WHERE email=?',('admin@webmap.local',)).fetchone()
        if not valid_username or not row or not verify_password(password,row['password_hash']):raise HTTPException(401,'Username or password is incorrect.')
    else:
        with store.connect() as db:row=db.execute('SELECT id,email,password_hash FROM users WHERE email=?',(email,)).fetchone()
        if not row or not verify_password(password,row['password_hash']):raise HTTPException(401,'Email or password is incorrect.')
    response.set_cookie(COOKIE_NAME,issue_session(row['id']),httponly=True,secure=os.getenv('WEBMAP_COOKIE_SECURE','false').lower()=='true',samesite=os.getenv('WEBMAP_COOKIE_SAMESITE','lax'),max_age=43200,path='/')
    return {'id':row['id'],'email':row['email']}

@app.post('/api/auth/logout')
def logout(response:Response):
    response.delete_cookie(COOKIE_NAME,path='/');return {'status':'signed_out'}

@app.get('/api/auth/me')
def auth_me(request:Request):
    uid=_user_id(request)
    if not uid:return {'authenticated':False,'auth_required':_auth_required}
    with store.connect() as db:row=db.execute('SELECT id,email,created_at FROM users WHERE id=?',(uid,)).fetchone()
    return {'authenticated':bool(row),'auth_required':_auth_required,'user':dict(row) if row else None}

def _project_or_404(project_id:int, user_id:int):
    with store.connect() as db:row=db.execute('SELECT * FROM research_projects WHERE id=? AND owner_user_id=?',(project_id,user_id)).fetchone()
    if not row:raise HTTPException(404,'Research project not found.')
    return dict(row)

@app.get('/api/research/projects')
def research_projects(request:Request):
    uid=_user_id(request)
    if not uid:raise HTTPException(401,'Sign in to use research projects.')
    with store.connect() as db:rows=db.execute('SELECT p.*,COUNT(pc.crawl_id) website_count FROM research_projects p LEFT JOIN research_project_crawls pc ON pc.project_id=p.id WHERE p.owner_user_id=? GROUP BY p.id ORDER BY p.updated_at DESC',(uid,)).fetchall()
    return {'items':[dict(r) for r in rows]}

@app.post('/api/research/projects',status_code=201)
def create_research_project(payload:dict,request:Request):
    uid=_user_id(request);name=str(payload.get('name','')).strip()
    if not uid:raise HTTPException(401,'Sign in to create a research project.')
    if not name or len(name)>120:raise HTTPException(422,'Project name must be 1 to 120 characters.')
    now=datetime.now(timezone.utc).isoformat()
    with store.connect() as db:cur=db.execute('INSERT INTO research_projects(owner_user_id,name,created_at,updated_at) VALUES(?,?,?,?)',(uid,name,now,now));project_id=cur.lastrowid
    return {'id':project_id,'name':name,'website_count':0,'created_at':now,'updated_at':now}

@app.patch('/api/research/projects/{project_id}')
def rename_research_project(project_id:int,payload:dict,request:Request):
    uid=_user_id(request);_project_or_404(project_id,uid);name=str(payload.get('name','')).strip()
    if not name or len(name)>120:raise HTTPException(422,'Project name must be 1 to 120 characters.')
    now=datetime.now(timezone.utc).isoformat()
    with store.connect() as db:db.execute('UPDATE research_projects SET name=?,updated_at=? WHERE id=?',(name,now,project_id))
    return {'id':project_id,'name':name,'updated_at':now}

@app.delete('/api/research/projects/{project_id}')
def delete_research_project(project_id:int,request:Request):
    uid=_user_id(request);_project_or_404(project_id,uid)
    with store.connect() as db:db.execute('DELETE FROM research_projects WHERE id=?',(project_id,))
    return {'deleted':True,'project_id':project_id}

@app.get('/api/research/projects/{project_id}/websites')
def project_websites(project_id:int,request:Request):
    _project_or_404(project_id,_user_id(request))
    with store.connect() as db:rows=db.execute('SELECT c.*,pc.added_at FROM research_project_crawls pc JOIN crawls c ON c.id=pc.crawl_id WHERE pc.project_id=? ORDER BY pc.added_at DESC',(project_id,)).fetchall()
    items=[]
    for row in rows:
        item=dict(row);item.pop('options_json',None);items.append(item)
    return {'items':items}

@app.post('/api/research/projects/{project_id}/websites/{crawl_id}',status_code=201)
def add_existing_website(project_id:int,crawl_id:str,request:Request):
    uid=_user_id(request);_project_or_404(project_id,uid)
    if not _owned_crawl(crawl_id,uid):raise HTTPException(404,'Crawl not found.')
    now=datetime.now(timezone.utc).isoformat()
    with store.connect() as db:db.execute('INSERT OR IGNORE INTO research_project_crawls(project_id,crawl_id,added_at) VALUES(?,?,?)',(project_id,crawl_id,now));db.execute('UPDATE research_projects SET updated_at=? WHERE id=?',(now,project_id))
    return {'project_id':project_id,'crawl_id':crawl_id,'added':True}

@app.delete('/api/research/projects/{project_id}/websites/{crawl_id}')
def remove_project_website(project_id:int,crawl_id:str,request:Request):
    _project_or_404(project_id,_user_id(request))
    with store.connect() as db:db.execute('DELETE FROM research_project_crawls WHERE project_id=? AND crawl_id=?',(project_id,crawl_id))
    return {'project_id':project_id,'crawl_id':crawl_id,'removed':True}

@app.post('/api/research/projects/{project_id}/websites',status_code=202)
def create_project_website(project_id:int,payload:CrawlCreate,request:Request):
    uid=_user_id(request);_project_or_404(project_id,uid)
    normalized=normalize_url(str(payload.url))
    if not normalized:raise HTTPException(422,'Only valid HTTP and HTTPS URLs are supported.')
    domain=urlsplit(normalized).hostname or '';crawl_id=str(uuid4());now=datetime.now(timezone.utc).isoformat()
    store.create_crawl(crawl_id,normalized,domain,payload.model_dump(exclude={'url'}),uid)
    with store.connect() as db:db.execute('INSERT INTO research_project_crawls(project_id,crawl_id,added_at) VALUES(?,?,?)',(project_id,crawl_id,now))
    scheduler.start(crawl_id)
    return get_crawl_or_404(crawl_id)

def _crawl_ids_arg(value:str,uid:int):
    ids=list(dict.fromkeys(x.strip() for x in value.split(',') if x.strip()))
    if not ids or len(ids)>50:raise HTTPException(422,'Select between 1 and 50 websites.')
    if any(not _owned_crawl(cid,uid) for cid in ids):raise HTTPException(404,'One or more websites were not found.')
    return ids

@app.get('/api/research/search')
def research_search(request:Request,crawl_ids:str=Query(min_length=1),q:str=Query(min_length=1,max_length=200),website:Optional[str]=None,content_type:Optional[str]=None,category:Optional[str]=None,status:Optional[str]=None,organisation:Optional[str]=None,date_from:Optional[str]=None,date_to:Optional[str]=None,geographic_location:Optional[str]=None,document_type:Optional[str]=None,limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0)):
    uid=_user_id(request)
    if not uid:raise HTTPException(401,'Sign in to search research projects.')
    ids=_crawl_ids_arg(crawl_ids,uid);terms=[x for x in re.findall(r'[\w@.+-]+',q) if x]
    if not terms:return {'items':[],'total':0,'limit':limit,'offset':offset}
    match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms);marks=','.join('?' for _ in ids);rows=[]
    with store.connect() as db:
        for table,source_kind in (('content_search','html'),('document_search','document')):
            try:
                found=db.execute(f'SELECT s.*,c.start_url,c.domain FROM {table} s JOIN crawls c ON c.id=s.crawl_id WHERE {table} MATCH ? AND s.crawl_id IN ({marks}) ORDER BY bm25({table}) LIMIT 500',(match,*ids)).fetchall()
            except Exception:found=[]
            for r in found:
                if content_type and r['content_type']!=content_type:continue
                if website and r['domain']!=website:continue
                if source_kind=='html':
                    page=db.execute('SELECT p.url,p.title FROM content_items i JOIN pages p ON p.id=i.page_id WHERE i.id=?',(r['content_id'],)).fetchone();url=page['url'] if page else r['start_url'];title=(page['title'] or url) if page else url;location=''
                else:
                    doc=db.execute('SELECT d.url,d.filename,d.source_page,d.file_type FROM documents d WHERE d.id=?',(r['document_id'],)).fetchone();url=doc['url'] if doc else r['start_url'];title=(r['title'] or doc['filename']) if doc else r['start_url'];location=r['location'] or ''
                    if document_type and (not doc or doc['file_type'].casefold()!=document_type.casefold()):continue
                rows.append({'kind':source_kind,'crawl_id':r['crawl_id'],'website':r['domain'],'title':title,'content_type':r['content_type'],'text':r['body'],'heading':r['heading'] if source_kind=='html' else None,'location':location,'source_url':url})
        opps=db.execute(f'SELECT s.*,c.start_url,c.domain FROM opportunity_search s JOIN crawls c ON c.id=s.crawl_id WHERE opportunity_search MATCH ? AND s.crawl_id IN ({marks}) ORDER BY bm25(opportunity_search) LIMIT 500',(match,*ids)).fetchall()
        for r in opps:
            if category and r['category']!=category:continue
            if status and r['status']!=status:continue
            if website and r['domain']!=website:continue
            src=db.execute('SELECT source_url,source_location,source_title FROM opportunity_sources WHERE opportunity_id=? ORDER BY id LIMIT 1',(int(r['opportunity_id']),)).fetchone()
            opportunity=db.execute('SELECT organisation,deadline_date,geographic_coverage FROM opportunities WHERE id=?',(int(r['opportunity_id']),)).fetchone()
            if organisation and organisation.casefold() not in (opportunity['organisation'] or '').casefold():continue
            if geographic_location and geographic_location.casefold() not in (opportunity['geographic_coverage'] or '').casefold():continue
            if date_from and (not opportunity['deadline_date'] or opportunity['deadline_date']<date_from):continue
            if date_to and (not opportunity['deadline_date'] or opportunity['deadline_date']>date_to):continue
            rows.append({'kind':'opportunity','crawl_id':r['crawl_id'],'website':r['domain'],'title':r['title'],'content_type':'opportunity','text':r['body'],'category':r['category'],'status':r['status'],'organisation':opportunity['organisation'],'date':opportunity['deadline_date'],'geographic_location':opportunity['geographic_coverage'],'location':src['source_location'] if src else None,'source_url':src['source_url'] if src else r['start_url']})
    rows.sort(key=lambda item:(item['title'] or '').casefold());return {'items':rows[offset:offset+limit],'total':len(rows),'limit':limit,'offset':offset}

@app.get('/api/research/opportunities')
def research_opportunities(request:Request,crawl_ids:str=Query(min_length=1),category:Optional[str]=None,status:Optional[str]=None,organisation:Optional[str]=None,deadline_after:Optional[str]=None,deadline_before:Optional[str]=None,min_funding:Optional[float]=None,max_funding:Optional[float]=None,geographic_coverage:Optional[str]=None,document_type:Optional[str]=None,sort:str='recent',limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    uid=_user_id(request)
    if not uid:raise HTTPException(401,'Sign in to view research opportunities.')
    ids=_crawl_ids_arg(crawl_ids,uid);where=['o.crawl_id IN ('+','.join('?' for _ in ids)+')'];params=list(ids)
    for col,val in (('o.category',category),('o.status',status)):
        if val:where.append(col+'=?');params.append(val)
    if organisation:where.append('o.organisation LIKE ?');params.append('%'+organisation+'%')
    if deadline_after:where.append('o.deadline_date>=?');params.append(deadline_after)
    if deadline_before:where.append('o.deadline_date<=?');params.append(deadline_before)
    if min_funding is not None:where.append('COALESCE(o.funding_amount_max_value,o.funding_amount_value)>=?');params.append(min_funding)
    if max_funding is not None:where.append('o.funding_amount_value<=?');params.append(max_funding)
    if geographic_coverage:where.append('o.geographic_coverage LIKE ?');params.append('%'+geographic_coverage+'%')
    if document_type:where.append('EXISTS(SELECT 1 FROM opportunity_sources s WHERE s.opportunity_id=o.id AND s.document_type=?)');params.append(document_type)
    order={'deadline':'CASE WHEN deadline_date IS NULL THEN 1 ELSE 0 END,deadline_date','funding':'COALESCE(funding_amount_value,0) DESC','confidence':'confidence DESC','recent':'last_discovered_at DESC'}.get(sort,'last_discovered_at DESC')
    with store.connect() as db:
        total=db.execute('SELECT COUNT(*) FROM opportunities o WHERE '+' AND '.join(where),params).fetchone()[0]
        items=[]
        for row in db.execute('SELECT o.* FROM opportunities o WHERE '+' AND '.join(where)+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall():
            item=_opportunity_item(db,row);item['sources']=[dict(s) for s in db.execute('SELECT id,source_url,source_location,source_title,document_type FROM opportunity_sources WHERE opportunity_id=? ORDER BY id',(item['id'],)).fetchall()];items.append(item)
    return {'items':items,'total':total,'limit':limit,'offset':offset}

@app.get('/api/research/organisations')
def research_organisations(request:Request,crawl_ids:str=Query(min_length=1),q:Optional[str]=None):
    uid=_user_id(request)
    if not uid:raise HTTPException(401,'Sign in to view organisations.')
    ids=_crawl_ids_arg(crawl_ids,uid);marks=','.join('?' for _ in ids)
    with store.connect() as db:
        rows=db.execute(f'SELECT o.organisation,COUNT(DISTINCT o.id) programme_count,COUNT(DISTINCT s.id) source_count,GROUP_CONCAT(DISTINCT c.domain) websites FROM opportunities o JOIN crawls c ON c.id=o.crawl_id LEFT JOIN opportunity_sources s ON s.opportunity_id=o.id WHERE o.crawl_id IN ({marks}) AND o.organisation IS NOT NULL AND TRIM(o.organisation)<>"" GROUP BY o.organisation COLLATE NOCASE ORDER BY o.organisation',tuple(ids)).fetchall()
        items=[]
        for row in rows:
            if q and q.casefold() not in row['organisation'].casefold():continue
            item=dict(row);item['programmes']=[dict(r) for r in db.execute(f'SELECT o.id,o.title,o.category,o.status,s.source_url,s.source_location FROM opportunities o JOIN crawls c ON c.id=o.crawl_id LEFT JOIN opportunity_sources s ON s.opportunity_id=o.id WHERE o.organisation=? COLLATE NOCASE AND o.crawl_id IN ({marks}) ORDER BY c.domain,o.title',(row['organisation'],*ids)).fetchall()];items.append(item)
    return {'items':items,'total':len(items),'note':'Organisation names and links come from extracted opportunity records. Type and location are omitted unless supported by source evidence.'}

@app.post('/api/research/opportunities/compare')
def compare_research_opportunities(payload:dict,request:Request):
    uid=_user_id(request);ids=payload.get('opportunity_ids',[])
    if not uid:raise HTTPException(401,'Sign in to compare opportunities.')
    if not isinstance(ids,list) or not 2<=len(ids)<=6:raise HTTPException(422,'Select between 2 and 6 opportunities.')
    output=[]
    with store.connect() as db:
        for raw_id in ids:
            row=db.execute('SELECT o.*,c.domain FROM opportunities o JOIN crawls c ON c.id=o.crawl_id WHERE o.id=?',(int(raw_id),)).fetchone()
            if not row:raise HTTPException(404,'Opportunity not found.')
            if not _owned_crawl(row['crawl_id'],uid):raise HTTPException(404,'Opportunity not found.')
            item=_opportunity_item(db,row);sources=[dict(x) for x in db.execute('SELECT id,source_url,source_location,source_title,section_heading FROM opportunity_sources WHERE opportunity_id=?',(int(raw_id),)).fetchall()]
            output.append({'id':int(raw_id),'title':row['title'],'organisation':item.get('organisation'),'category':item.get('category'),'programme':item.get('subcategory'),'funding':item.get('funding_amount_original'),'eligibility':item.get('eligibility'),'geography':item.get('geographic_coverage'),'beneficiaries':item.get('target_beneficiaries'),'application':item.get('application_process'),'required_documents':item.get('required_documents'),'deadline':item.get('deadline_original'),'duration':item.get('programme_duration'),'status':item.get('status'),'sources':sources})
    return {'items':output,'missing_value':'Not specified'}

@app.get('/api/research/projects/{project_id}/export.csv')
def export_project_csv(project_id:int,request:Request):
    _project_or_404(project_id,_user_id(request))
    with store.connect() as db:rows=db.execute('SELECT o.*,c.domain FROM research_project_crawls pc JOIN opportunities o ON o.crawl_id=pc.crawl_id JOIN crawls c ON c.id=o.crawl_id WHERE pc.project_id=? ORDER BY c.domain,o.title',(project_id,)).fetchall()
    output=io.StringIO();writer=csv.writer(output);writer.writerow(['title','website','organisation','category','funding','eligibility','geography','beneficiaries','application','required_documents','deadline','duration','status','evidence','source_url','source_location'])
    with store.connect() as db:
        for row in rows:
            src=db.execute('SELECT source_url,source_location FROM opportunity_sources WHERE opportunity_id=? ORDER BY id LIMIT 1',(row['id'],)).fetchone()
            evidence=' | '.join(r['evidence_text'] for r in db.execute('SELECT evidence_text FROM opportunity_evidence WHERE opportunity_id=? ORDER BY id LIMIT 5',(row['id'],)).fetchall())
            writer.writerow([row['title'],row['domain'],row['organisation'],row['category'],row['funding_amount_original'],row['eligibility'],row['geographic_coverage'],row['target_beneficiaries'],row['application_process'],row['required_documents_json'],row['deadline_original'],row['programme_duration'],row['status'],evidence,src['source_url'] if src else '',src['source_location'] if src else ''])
    return StreamingResponse(iter([output.getvalue()]),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="webmap-project-{project_id}.csv"'})

def _project_report(project_id:int,uid:int):
    project=_project_or_404(project_id,uid)
    with store.connect() as db:
        websites=[dict(r) for r in db.execute('SELECT c.id,c.domain,c.start_url,c.status,c.pages_discovered,c.documents_discovered FROM research_project_crawls pc JOIN crawls c ON c.id=pc.crawl_id WHERE pc.project_id=? ORDER BY c.domain',(project_id,)).fetchall()]
        opportunities=db.execute('SELECT o.*,c.domain FROM research_project_crawls pc JOIN opportunities o ON o.crawl_id=pc.crawl_id JOIN crawls c ON c.id=o.crawl_id WHERE pc.project_id=? ORDER BY c.domain,o.title',(project_id,)).fetchall()
        docs=db.execute('SELECT d.filename,d.url,d.file_type,d.extraction_status,c.domain FROM research_project_crawls pc JOIN documents d ON d.crawl_id=pc.crawl_id JOIN crawls c ON c.id=d.crawl_id WHERE pc.project_id=? ORDER BY c.domain,d.filename',(project_id,)).fetchall()
        orgs=db.execute('SELECT DISTINCT o.organisation FROM research_project_crawls pc JOIN opportunities o ON o.crawl_id=pc.crawl_id WHERE pc.project_id=? AND o.organisation IS NOT NULL ORDER BY o.organisation',(project_id,)).fetchall()
        findings=[]
        for o in opportunities:
            src=db.execute('SELECT source_url,source_location,source_title FROM opportunity_sources WHERE opportunity_id=? ORDER BY id LIMIT 1',(o['id'],)).fetchone()
            evidence=[r['evidence_text'] for r in db.execute('SELECT evidence_text FROM opportunity_evidence WHERE opportunity_id=? ORDER BY id LIMIT 5',(o['id'],)).fetchall()]
            findings.append({'title':o['title'],'domain':o['domain'],'organisation':o['organisation'],'category':o['category'],'funding':o['funding_amount_original'],'eligibility':o['eligibility'],'deadline':o['deadline_original'],'status':o['status'],'source_url':src['source_url'] if src else None,'source_location':src['source_location'] if src else None,'evidence':evidence})
    return project,websites,findings,[dict(r) for r in docs],[r['organisation'] for r in orgs]

@app.get('/api/research/projects/{project_id}/export')
def export_project_report(project_id:int,request:Request,format:str=Query('pdf',pattern='^(pdf|docx)$')):
    uid=_user_id(request);project,websites,findings,docs,orgs=_project_report(project_id,uid)
    lines=[f"WebMap research report: {project['name']}",'',f"Websites examined: {len(websites)}"]
    for site in websites:lines.append(f"• {site['domain']} — {site['status']}; {site['pages_discovered']} pages, {site['documents_discovered']} documents — {site['start_url']}")
    lines.extend(['',f"Organisations identified: {len(orgs)}"]+[f'• {name}' for name in orgs])
    lines.extend(['',f"Opportunities discovered: {len(findings)}"])
    for item in findings:
        lines.extend(['',item['title'],f"Website: {item['domain']} | Organisation: {item['organisation'] or 'Not specified'} | Category: {item['category'] or 'Not specified'}",f"Funding: {item['funding'] or 'Not specified'} | Eligibility: {item['eligibility'] or 'Not specified'}",f"Deadline: {item['deadline'] or 'Not specified'} | Status: {item['status'] or 'Unknown'}",f"Source: {item['source_url'] or 'Not recorded'}"+(f" — {item['source_location']}" if item['source_location'] else '')])
        for evidence in item['evidence']:lines.append(f"Evidence: {evidence[:1200]}")
    lines.extend(['',f"Relevant documents: {len(docs)}"]+[f"• {d['filename']} ({d['file_type']}, {d['extraction_status']}) — {d['url']}" for d in docs])
    lines.extend(['','Limitations and information gaps','Fields marked Not specified were not present in the stored extracted records. Dynamic or inaccessible website content may not be represented. Verify details against each original source before acting.'])
    if format=='docx':
        try:
            from docx import Document
        except ImportError:raise HTTPException(501,'DOCX export requires python-docx.')
        report=Document();report.add_heading(f"WebMap research report: {project['name']}",0)
        for line in lines[2:]:
            if line.startswith('Websites examined:') or line.startswith('Organisations identified:') or line.startswith('Opportunities discovered:') or line.startswith('Relevant documents:') or line=='Limitations and information gaps':report.add_heading(line,level=1)
            elif line:report.add_paragraph(line)
        stream=io.BytesIO();report.save(stream);stream.seek(0)
        return StreamingResponse(stream,media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',headers={'Content-Disposition':f'attachment; filename="webmap-project-{project_id}.docx"'})
    import fitz
    pdf=fitz.open();page=pdf.new_page();y=50
    for line in lines:
        if y>790:page=pdf.new_page();y=50
        rect=fitz.Rect(48,y,560,y+36);height=page.insert_textbox(rect,line or ' ',fontsize=11,fontname='helv',lineheight=1.2)
        if height<0:
            page=pdf.new_page();y=50;page.insert_textbox(fitz.Rect(48,y,560,y+80),line,fontsize=10,fontname='helv');y+=60
        else:y+=max(20,42-height)
    stream=io.BytesIO(pdf.tobytes());pdf.close()
    return StreamingResponse(stream,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="webmap-project-{project_id}.pdf"'})

@app.get('/api/research/graph')
def combined_research_graph(request:Request,crawl_ids:str=Query(min_length=1),view:str='relationships',limit:int=Query(250,ge=1,le=500),node_type:Optional[str]=None,edge_type:Optional[str]=None):
    uid=_user_id(request)
    if not uid:raise HTTPException(401,'Sign in to view research maps.')
    ids=_crawl_ids_arg(crawl_ids,uid)
    if view not in ('hierarchy','relationships','opportunities'):raise HTTPException(422,'Unknown graph view.')
    nodes=[];edges=[];remaining=limit
    for cid in ids:
        if remaining<=0:break
        graph=initial_graph(store,cid,view,remaining,node_type,edge_type);nodes.extend(graph.get('nodes',[]));edges.extend(graph.get('edges',[]));remaining-=len(graph.get('nodes',[]))
    return {'nodes':nodes,'edges':edges,'website_count':len(ids),'truncated':len(nodes)>=limit,'cross_website_relationships':False,'note':'Each website graph uses recorded source relationships. No cross-site relationship is inferred.'}

@app.get('/api/crawls')
def recent_crawls(limit:int=Query(100,ge=1,le=500),request:Request=None):
    if not _auth_required:return {'items':store.recent_crawls(limit)}
    uid=_user_id(request)
    with store.connect() as db:ids=[r['id'] for r in db.execute('SELECT id FROM crawls WHERE owner_user_id=? ORDER BY created_at DESC LIMIT ?',(uid,limit)).fetchall()]
    return {'items':[store.get_crawl(cid) for cid in ids]}

@app.get('/api/statistics')
def actual_statistics(request:Request):
    uid=_user_id(request);where=' WHERE owner_user_id=?' if _auth_required else '';params=(uid,) if _auth_required else ()
    with store.connect() as db:
        crawls=db.execute('SELECT COUNT(*) FROM crawls'+where,params).fetchone()[0]
        pages_count=db.execute('SELECT COUNT(*) FROM pages p JOIN crawls c ON c.id=p.crawl_id'+(' WHERE c.owner_user_id=?' if _auth_required else ''),params).fetchone()[0]
        documents_count=db.execute('SELECT COUNT(*) FROM documents d JOIN crawls c ON c.id=d.crawl_id'+(' WHERE c.owner_user_id=?' if _auth_required else ''),params).fetchone()[0]
        opportunity_count=db.execute('SELECT COUNT(*) FROM opportunities o JOIN crawls c ON c.id=o.crawl_id'+(' WHERE c.owner_user_id=?' if _auth_required else ''),params).fetchone()[0]
    return {'websites':crawls,'pages':pages_count,'documents':documents_count,'opportunities':opportunity_count}

@app.post('/api/crawls',status_code=202)
def create_crawl(payload:CrawlCreate,request:Request=None):
    normalized=normalize_url(str(payload.url))
    if not normalized:raise HTTPException(422,'Only valid HTTP and HTTPS URLs are supported.')
    parts=urlsplit(normalized);domain=parts.hostname or ''
    options=payload.model_dump(exclude={'url'})
    crawl_id=str(uuid4());store.create_crawl(crawl_id,normalized,domain,options,_user_id(request));scheduler.start(crawl_id)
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
def search_opportunities(q:str=Query(min_length=1,max_length=200),crawl_id:Optional[str]=None,category:Optional[str]=None,organisation:Optional[str]=None,status:Optional[str]=None,deadline_after:Optional[str]=None,deadline_before:Optional[str]=None,min_funding:Optional[float]=None,max_funding:Optional[float]=None,source_website:Optional[str]=None,geographic_coverage:Optional[str]=None,document_type:Optional[str]=None,limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0),request:Request=None):
    terms=[x for x in __import__('re').findall(r'[\w@.+-]+',q) if x]
    if not terms:return {'query':q,'items':[],'total':0,'limit':limit,'offset':offset}
    match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms)
    where,filters=_opportunity_filters(crawl_id,category,organisation,status,deadline_after,deadline_before,min_funding,max_funding,source_website,geographic_coverage,None,document_type)
    where=(where+' AND ' if where else ' WHERE ')+'o.id IN (SELECT CAST(opportunity_id AS INTEGER) FROM opportunity_search WHERE opportunity_search MATCH ?)'
    params=(*filters,match)
    if _auth_required:
        uid=_user_id(request)
        with store.connect() as db:owned=[r['id'] for r in db.execute('SELECT id FROM crawls WHERE owner_user_id=?',(uid,)).fetchall()]
        if not owned:return {'query':q,'items':[],'total':0,'limit':limit,'offset':offset}
        where+=' AND o.crawl_id IN ('+','.join('?' for _ in owned)+')';params=(*params,*owned)
    try:
        with store.connect() as db:
            total=db.execute('SELECT COUNT(*) FROM opportunities o'+where,params).fetchone()[0]
            rows=db.execute('SELECT o.* FROM opportunities o'+where+' ORDER BY o.last_discovered_at DESC LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
            items=[_opportunity_item(db,row) for row in rows]
    except Exception as exc:raise HTTPException(400,f'Invalid search query: {exc}')
    return {'query':q,'items':items,'total':total,'limit':limit,'offset':offset}

@app.get('/api/opportunities/categories')
def opportunity_categories(crawl_id:Optional[str]=None,request:Request=None):
    from backend.app.discovery.engine import ensure_registry
    ensure_registry(store)
    if _auth_required and crawl_id and not _owned_crawl(crawl_id,_user_id(request)):raise HTTPException(404,'Crawl not found.')
    with store.connect() as db:
        if _auth_required and not crawl_id:
            rows=db.execute('SELECT c.category_id,c.label,c.description,COUNT(o.id) count FROM opportunity_categories c LEFT JOIN opportunities o ON o.category=c.category_id AND o.crawl_id IN (SELECT id FROM crawls WHERE owner_user_id=?) GROUP BY c.category_id ORDER BY c.label',(_user_id(request),)).fetchall()
        else:rows=db.execute('SELECT c.category_id,c.label,c.description,COUNT(o.id) count FROM opportunity_categories c LEFT JOIN opportunities o ON o.category=c.category_id'+(' AND o.crawl_id=?' if crawl_id else '')+' GROUP BY c.category_id ORDER BY c.label',(crawl_id,) if crawl_id else ()).fetchall()
    return {'items':[dict(row) for row in rows]}

@app.get('/api/opportunities/statistics')
def opportunity_statistics(crawl_id:Optional[str]=None,request:Request=None):
    if _auth_required and crawl_id and not _owned_crawl(crawl_id,_user_id(request)):raise HTTPException(404,'Crawl not found.')
    if _auth_required and not crawl_id:
        uid=_user_id(request)
        with store.connect() as db:
            total=db.execute('SELECT COUNT(*) FROM opportunities o JOIN crawls c ON c.id=o.crawl_id WHERE c.owner_user_id=?',(uid,)).fetchone()[0]
            statuses={r['status']:r['n'] for r in db.execute('SELECT o.status,COUNT(*) n FROM opportunities o JOIN crawls c ON c.id=o.crawl_id WHERE c.owner_user_id=? GROUP BY o.status',(uid,)).fetchall()}
            cats=db.execute('SELECT COUNT(DISTINCT o.category) FROM opportunities o JOIN crawls c ON c.id=o.crawl_id WHERE c.owner_user_id=?',(uid,)).fetchone()[0]
        return {'total':total,'open':statuses.get('Open',0),'upcoming':statuses.get('Upcoming',0),'closed':statuses.get('Closed',0),'needs_verification':statuses.get('Needs verification',0),'categories':cats,'statuses':statuses}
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
