"""Incremental deterministic discovery over existing HTML and document extraction rows."""
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from backend.app.database.store import timestamp
from .classifier import classify_group
from .normalization import normalize, tokens

RULE_VERSION=1
REGISTRY=Path(__file__).with_name('keyword_registry.json')
RULES=Path(__file__).with_name('rule_registry.json')
CATEGORY_LABELS={
 'funding':'Funding and grants','csr':'CSR programmes','government_scheme':'Government schemes and subsidies',
 'fellowship_scholarship':'Fellowships and scholarships','research':'Research grants and calls',
 'ngo_foundation':'NGO and foundation funding','agriculture':'Agriculture and natural farming',
 'environment':'Environment and climate','training':'Training and capacity building','careers':'Jobs and internships',
 'tenders':'Tenders and proposals','awards':'Awards and nominations','publications_policy':'Publications and policy calls'
}

def registries():
    with REGISTRY.open(encoding='utf-8') as f:keywords=json.load(f)
    with RULES.open(encoding='utf-8') as f:rules=json.load(f)
    return keywords,rules

def ensure_registry(store):
    keywords,rules=registries();now=timestamp()
    labels=keywords.get('category_labels',CATEGORY_LABELS)
    with store.connect() as db:
        for key in sorted(labels):
            db.execute('INSERT INTO opportunity_categories(category_id,label,description,keywords_json,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(category_id) DO UPDATE SET label=excluded.label,description=excluded.description,keywords_json=excluded.keywords_json,updated_at=excluded.updated_at',(key,labels[key],'Deterministic opportunity category defined by the local keyword registry.',json.dumps(keywords.get(key,[]),ensure_ascii=False),now))
        for rule in rules['rules']:
            db.execute('INSERT INTO opportunity_rules(rule_id,description,registry_version,updated_at) VALUES(?,?,?,?) ON CONFLICT(rule_id) DO UPDATE SET description=excluded.description,registry_version=excluded.registry_version,updated_at=excluded.updated_at',(rule['id'],rule['description'],rules['version'],now))

def create_run(store,crawl_id,force_reprocess=False):
    ensure_registry(store)
    _,rules=registries()
    with store.connect() as db:
        current=db.execute('SELECT id FROM opportunity_extraction_runs WHERE crawl_id=? AND status="running"',(crawl_id,)).fetchone()
        if current:return None
        try:
            cur=db.execute('INSERT INTO opportunity_extraction_runs(crawl_id,status,force_reprocess,started_at,registry_version) VALUES(?,?,?,?,?)',(crawl_id,'running',int(force_reprocess),timestamp(),rules.get('version',RULE_VERSION)))
            return cur.lastrowid
        except sqlite3.IntegrityError:return None

def run_discovery(store,crawl_id,run_id,force_reprocess=False):
    keywords,rules=registries();ensure_registry(store)
    with store.connect() as db:db.execute('UPDATE opportunity_extraction_runs SET status="running",started_at=?,last_error=NULL WHERE id=? AND crawl_id=?',(timestamp(),run_id,crawl_id))
    try:
        for iterator in (iter_html_groups(store,crawl_id),iter_document_groups(store,crawl_id)):
            for group in iterator:
                try:_process_group(store,crawl_id,run_id,group,keywords,rules,force_reprocess)
                except Exception as exc:
                    with store.connect() as db:
                        db.execute('UPDATE opportunity_extraction_runs SET error_count=error_count+1,last_error=? WHERE id=?',(str(exc)[:2000],run_id))
                        StoreActivity(store,db,crawl_id,f'Opportunity source skipped after processing error: {str(exc)[:300]}')
        with store.connect() as db:
            run=db.execute('SELECT processed_inputs,skipped_inputs,candidates_found FROM opportunity_extraction_runs WHERE id=?',(run_id,)).fetchone()
            written=db.execute('SELECT COUNT(*) FROM opportunities WHERE crawl_id=? AND last_run_id=?',(crawl_id,run_id)).fetchone()[0]
            total=run['processed_inputs']+run['skipped_inputs']
            db.execute('UPDATE opportunity_extraction_runs SET status="complete",finished_at=?,total_inputs=?,opportunities_written=? WHERE id=?',(timestamp(),total,written,run_id))
            StoreActivity(store,db,crawl_id,f'Opportunity discovery completed: {run["candidates_found"]} candidates, {written} opportunities updated.')
    except Exception as exc:
        with store.connect() as db:
            db.execute('UPDATE opportunity_extraction_runs SET status="failed",finished_at=?,error_count=error_count+1,last_error=? WHERE id=?',(timestamp(),str(exc)[:2000],run_id))
            StoreActivity(store,db,crawl_id,f'Opportunity discovery failed: {str(exc)[:500]}')

def StoreActivity(store,db,crawl_id,message):store.activity(db,crawl_id,'info',message)

def iter_html_groups(store,crawl_id):
    with store.connect() as db:page_ids=[r['id'] for r in db.execute('SELECT id FROM pages WHERE crawl_id=? AND extracted_at IS NOT NULL ORDER BY id',(crawl_id,)).fetchall()]
    for start in range(0,len(page_ids),100):
        for page_id in page_ids[start:start+100]:
            with store.connect() as db:
                page=db.execute('SELECT p.url,p.title,p.parent_url,x.meta_json FROM pages p LEFT JOIN extracted_pages x ON x.page_id=p.id WHERE p.id=? AND p.crawl_id=?',(page_id,crawl_id)).fetchone()
                rows=db.execute('SELECT ci.*,(SELECT p.heading FROM content_items p WHERE p.id=ci.parent_content_id) AS parent_heading FROM content_items ci WHERE ci.crawl_id=? AND ci.page_id=? ORDER BY ci.id',(crawl_id,page_id)).fetchall()
            if not page:continue
            groups={}
            for row in rows:
                item=dict(row)
                if item['content_type']=='inline_link':
                    section=item.get('section_heading') or item.get('heading') or item.get('parent_heading') or 'Page content'
                    key=normalize(section) or 'page content'
                    group=groups.setdefault(key,{'source_kind':'html','crawl_id':crawl_id,'page_id':page_id,'source_url':page['url'],'parent_page_url':page['parent_url'],'title':page['title'],'heading':section,'section_heading':section,'records':[],'links':[],'has_table':False,'document_id':None,'document_type':None,'source_location':None})
                    if item.get('original_link'):group['links'].append({'url':item['original_link'],'text':item.get('content_text') or '','content_id':item.get('id')})
                    continue
                if item['content_type'] not in {'heading','paragraph','list','table','accordion','tab','tab_panel','blockquote','highlight','date','embedded_resource'}:continue
                section=item.get('section_heading') or item.get('heading') or 'Page content'
                key=normalize(section) or 'page content';group=groups.setdefault(key,{'source_kind':'html','crawl_id':crawl_id,'page_id':page_id,'source_url':page['url'],'parent_page_url':page['parent_url'],'title':page['title'],'heading':section,'section_heading':section,'records':[],'links':[],'has_table':False,'document_id':None,'document_type':None,'source_location':None})
                data=_json(item.get('data_json'));text=item.get('content_text') or ''
                if data is not None:text=(text+'\n'+_plain(data)).strip()
                item['text']=text;group['records'].append(item)
                if item['content_type']=='table':group['has_table']=True
                if item.get('original_link'):group['links'].append({'url':item['original_link'],'text':text})
                group['links'].extend(_links(data))
            inline_links_by_container={}
            for row in rows:
                link_item=dict(row)
                if link_item.get('content_type')!='inline_link' or not link_item.get('original_link'):continue
                selector=str(link_item.get('selector') or '')
                if '/' in selector:
                    container=selector.rsplit('/',1)[0]
                    inline_links_by_container.setdefault(container,[]).append({'url':link_item['original_link'],'text':link_item.get('content_text') or '','content_id':link_item.get('id')})
            for group in groups.values():
                group['text']='\n'.join(item['text'] for item in group['records'] if item['text'])
                group['source_anchor']=next((r.get('source_anchor') for r in group['records'] if r.get('source_anchor')),None)
                # Associate separately stored anchors only when their DOM
                # container matches this section, avoiding cross-program links.
                containers={str(record.get('selector') or '').rsplit('/',1)[0] for record in group['records'] if record.get('selector') and '/' in str(record.get('selector'))}
                for container in containers:
                    for link in inline_links_by_container.get(container,()):
                        if link not in group['links']:group['links'].append(link)
                group['source_key']=f'html:{page_id}:{normalize(group["section_heading"])}'
                if group['text'].strip():yield group

def iter_document_groups(store,crawl_id):
    with store.connect() as db:docs=[dict(r) for r in db.execute('SELECT d.*,m.title AS document_title,m.metadata_json FROM documents d LEFT JOIN document_metadata m ON m.document_id=d.id WHERE d.crawl_id=? AND d.extraction_status IN ("complete","duplicate") ORDER BY d.id',(crawl_id,)).fetchall()]
    for doc in docs:
        canonical_id=doc.get('duplicate_of_id') or doc['id']
        with store.connect() as db:metadata=db.execute('SELECT title,metadata_json FROM document_metadata WHERE document_id=?',(canonical_id,)).fetchone()
        title=(metadata['title'] if metadata else None) or doc.get('document_title') or doc['filename']
        if doc['file_type'] in {'xlsx','xls','csv'}:
            yield from _spreadsheet_groups(store,crawl_id,doc,canonical_id,title)
            continue
        with store.connect() as db:rows=[dict(r) for r in db.execute('SELECT * FROM document_content WHERE document_id=? ORDER BY id',(canonical_id,)).fetchall()]
        groups={}
        for row in rows:
            if row['content_type']=='hyperlink':continue
            loc=('page',row['page_number']) if row['page_number'] else ('slide',row['slide_number']) if row['slide_number'] else ('document',row['heading'] or '')
            heading=row.get('heading') or title
            key=(loc,normalize(row.get('heading') or ''))
            group=groups.setdefault(key,_document_group(crawl_id,doc,title,loc,heading))
            row['text']=(row.get('text') or '')
            if row.get('data_json'):
                data=_json(row['data_json']);row['text']=(row['text']+'\n'+_plain(data)).strip();group['links'].extend(_links(data))
            group['records'].append(row)
            if row['content_type']=='table':group['has_table']=True
        for group in groups.values():
            group['text']='\n'.join(r['text'] for r in group['records'] if r['text'])
            group['source_key']=f'document:{doc["id"]}:{group["source_location"]}:{normalize(group["heading"] or "")}'
            if group['text'].strip():yield group

def _spreadsheet_groups(store,crawl_id,doc,canonical_id,title):
    with store.connect() as db:
        rows=db.execute('SELECT c.* FROM document_content c WHERE c.document_id=? AND c.content_type="spreadsheet_row" ORDER BY c.id',(canonical_id,)).fetchall()
    header_cache={}
    for row in rows:
        item=dict(row);sheet=item.get('sheet_name') or 'Sheet';row_number=item.get('row_number')
        if row_number and row_number!=1 and sheet not in header_cache:
            with store.connect() as db:header=db.execute('SELECT text FROM spreadsheet_rows sr JOIN spreadsheet_sheets ss ON ss.id=sr.sheet_id WHERE ss.document_id=? AND ss.sheet_name=? AND sr.row_number=1',(canonical_id,sheet)).fetchone()
            header_cache[sheet]=header['text'] if header else ''
        text=' | '.join(v for v in (header_cache.get(sheet,''),item.get('text') or '') if v)
        item['text']=text
        loc=f'{sheet} · Row {row_number}' if row_number else sheet
        group=_document_group(crawl_id,doc,title,('sheet',sheet,row_number),item.get('heading') or loc)
        group['records']=[item];group['text']=text;group['has_table']=True
        group['links'].extend(_links(_json(item.get('data_json'))))
        group['source_key']=f'document:{doc["id"]}:{loc}'
        if text.strip():yield group

def _document_group(crawl_id,doc,title,loc,heading):
    if loc[0]=='page':source_loc=f'page:{loc[1]}';page=loc[1];sheet=row=slide=None
    elif loc[0]=='slide':source_loc=f'slide:{loc[1]}';page=sheet=row=None;slide=loc[1]
    elif loc[0]=='sheet':source_loc=f'{loc[1]}:row:{loc[2]}';page=slide=None;sheet=loc[1];row=loc[2]
    else:source_loc='document';page=sheet=row=slide=None
    return {'source_kind':'document','crawl_id':crawl_id,'page_id':None,'source_url':doc['url'],'parent_page_url':doc['source_page'],'title':title,'heading':heading,'section_heading':heading,'records':[],'links':[],'has_table':False,'document_id':doc['id'],'canonical_document_id':doc.get('duplicate_of_id') or doc['id'],'document_type':doc['file_type'],'source_location':source_loc,'page_number':page,'sheet_name':sheet,'row_number':row,'slide_number':slide}

def _process_group(store,crawl_id,run_id,group,keywords,rules,force):
    text=group['text'];fingerprint=hashlib.sha256((str(rules.get('version',RULE_VERSION))+'|'+json.dumps([text,group['source_url'],group['source_location'],group['heading']],ensure_ascii=False,sort_keys=True)).encode()).hexdigest()
    with store.connect() as db:
        existing=db.execute('SELECT fingerprint FROM opportunity_discovery_inputs WHERE crawl_id=? AND source_kind=? AND source_key=?',(crawl_id,group['source_kind'],group['source_key'])).fetchone()
        if existing and existing['fingerprint']==fingerprint and not force:
            db.execute('UPDATE opportunity_extraction_runs SET skipped_inputs=skipped_inputs+1 WHERE id=?',(run_id,))
            db.execute('UPDATE opportunity_discovery_inputs SET last_run_id=? WHERE crawl_id=? AND source_kind=? AND source_key=?',(run_id,crawl_id,group['source_kind'],group['source_key']))
            return
    candidate=classify_group(group,keywords,rules)
    with store.connect() as db:
        db.execute('INSERT INTO opportunity_discovery_inputs(crawl_id,source_kind,source_key,fingerprint,last_run_id,processed_at) VALUES(?,?,?,?,?,?) ON CONFLICT(crawl_id,source_kind,source_key) DO UPDATE SET fingerprint=excluded.fingerprint,last_run_id=excluded.last_run_id,processed_at=excluded.processed_at',(crawl_id,group['source_kind'],group['source_key'],fingerprint,run_id,timestamp()))
        db.execute('UPDATE opportunity_extraction_runs SET processed_inputs=processed_inputs+1 WHERE id=?',(run_id,))
        if not candidate:return
        db.execute('UPDATE opportunity_extraction_runs SET candidates_found=candidates_found+1 WHERE id=?',(run_id,))
        opp_id=_upsert_opportunity(db,crawl_id,run_id,candidate)
        source_fingerprint=hashlib.sha256((group['source_key']+'|'+fingerprint).encode()).hexdigest()
        first=group['records'][0] if group['records'] else {}
        source_url=group.get('source_anchor') or group['source_url']
        cur=db.execute('INSERT OR IGNORE INTO opportunity_sources(opportunity_id,crawl_id,source_kind,html_content_id,document_id,document_content_id,source_url,parent_page_url,source_title,source_location,section_heading,extraction_method,document_type,source_fingerprint,discovered_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(opp_id,crawl_id,group['source_kind'],first.get('id') if group['source_kind']=='html' else None,group.get('canonical_document_id') if group['source_kind']=='document' else None,first.get('id') if group['source_kind']=='document' else None,source_url,group.get('parent_page_url'),group.get('title'),group.get('source_location'),group.get('section_heading'),first.get('extraction_method'),group.get('document_type'),source_fingerprint,timestamp()))
        source=db.execute('SELECT id FROM opportunity_sources WHERE crawl_id=? AND source_fingerprint=?',(crawl_id,source_fingerprint)).fetchone();source_id=source['id']
        for fact in candidate['evidence']:
            supporting=next((record for record in group['records'] if fact['text'] in (record.get('text') or '')),first)
            if fact['field_name']=='application_url':supporting=next((link for link in group['links'] if link.get('url')==fact['text'] and link.get('content_id')),supporting)
            evidence_hash=hashlib.sha256((fact['field_name']+'|'+fact['text']).encode()).hexdigest()
            db.execute('INSERT OR IGNORE INTO opportunity_evidence(opportunity_id,source_id,field_name,evidence_text,matched_keywords_json,rule_ids_json,content_id,document_content_id,source_location,evidence_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(opp_id,source_id,fact['field_name'],fact['text'],json.dumps(fact.get('matched_keywords',[]),ensure_ascii=False),json.dumps(fact.get('rule_ids',[])),(supporting.get('id') or supporting.get('content_id')) if group['source_kind']=='html' else None,supporting.get('id') if group['source_kind']=='document' else None,group.get('source_location'),evidence_hash,timestamp()))
        _index_opportunity(db,opp_id,crawl_id,candidate)

def _upsert_opportunity(db,crawl_id,run_id,candidate):
    norm_title=normalize(candidate['title']);org=normalize(candidate.get('organisation') or '')
    canonical=hashlib.sha256((candidate['category']+'|'+norm_title+'|'+org+'|'+('historical' if candidate['status']=='Historical' else 'active')).encode()).hexdigest()
    row=db.execute('SELECT * FROM opportunities WHERE crawl_id=? AND canonical_key=?',(crawl_id,canonical)).fetchone()
    if not row:
        candidates=db.execute('SELECT * FROM opportunities WHERE crawl_id=?',(crawl_id,)).fetchall()
        candidate_tokens=tokens(candidate['title'])
        for existing in candidates:
            old_status=existing['status'];new_status=candidate['status']
            if (old_status=='Historical') != (new_status=='Historical'):continue
            old_org=normalize(existing['organisation'] or '')
            if org and old_org and org!=old_org:continue
            same_app=bool(candidate.get('application_url') and existing['application_url'] and candidate['application_url'].rstrip('/')==existing['application_url'].rstrip('/'))
            if existing['category']!=candidate['category'] and not same_app:continue
            old_tokens=tokens(existing['title']);overlap=len(candidate_tokens&old_tokens)/max(1,len(candidate_tokens|old_tokens))
            if same_app or normalize(existing['title'])==norm_title or overlap>=0.86:
                row=existing;canonical=existing['canonical_key'];break
    fields=(candidate['title'],candidate['category'],candidate.get('subcategory'),candidate.get('organisation'),candidate.get('description'),candidate.get('funding_amount_original'),candidate.get('funding_amount_value'),candidate.get('funding_amount_max_value'),candidate.get('funding_amount_range_original'),candidate.get('currency'),candidate.get('eligibility'),candidate.get('geographic_coverage'),candidate.get('target_beneficiaries'),candidate.get('application_process'),json.dumps(candidate.get('required_documents',[]),ensure_ascii=False),candidate.get('application_start_date'),candidate.get('deadline_original'),candidate.get('deadline_date'),candidate.get('programme_duration'),candidate.get('contact_email'),candidate.get('contact_phone'),candidate.get('application_url'),candidate['status'],candidate['confidence'],candidate['completeness'],candidate['explanation'],json.dumps(candidate['matched_keywords'],ensure_ascii=False),json.dumps(candidate['rule_ids']),timestamp(),timestamp(),run_id)
    if row:
        opp_id=row['id'];previous=row['status']
        # Preserve non-empty facts from earlier pages/sources when merging duplicates,
        # rather than wiping a stored amount, deadline, or eligibility with None.
        replace=candidate['completeness']>=row['completeness'] or candidate['status']!=previous
        def pick(key,val):
            return val if val not in (None,'','[]') else row[key]
        if replace:
            new_status=candidate['status'] if previous in (candidate['status'],'Unknown','Needs verification') else 'Needs verification' if previous!='Historical' else previous
            merged_req_docs=candidate.get('required_documents') or json.loads(row['required_documents_json'] or '[]')
            merged_kw=list(dict.fromkeys(json.loads(row['matched_keywords_json'] or '[]')+candidate['matched_keywords']))
            merged_rules=list(dict.fromkeys(json.loads(row['rule_ids_json'] or '[]')+candidate['rule_ids']))
            merged_fields=(
                pick('title',candidate['title']),
                row['category'] if row['completeness']>candidate['completeness'] else candidate['category'],
                pick('subcategory',candidate.get('subcategory')),
                pick('organisation',candidate.get('organisation')),
                pick('description',candidate.get('description')),
                pick('funding_amount_original',candidate.get('funding_amount_original')),
                pick('funding_amount_value',candidate.get('funding_amount_value')),
                pick('funding_amount_max_value',candidate.get('funding_amount_max_value')),
                pick('funding_amount_range_original',candidate.get('funding_amount_range_original')),
                pick('currency',candidate.get('currency')),
                pick('eligibility',candidate.get('eligibility')),
                pick('geographic_coverage',candidate.get('geographic_coverage')),
                pick('target_beneficiaries',candidate.get('target_beneficiaries')),
                pick('application_process',candidate.get('application_process')),
                json.dumps(merged_req_docs,ensure_ascii=False),
                pick('application_start_date',candidate.get('application_start_date')),
                pick('deadline_original',candidate.get('deadline_original')),
                pick('deadline_date',candidate.get('deadline_date')),
                pick('programme_duration',candidate.get('programme_duration')),
                pick('contact_email',candidate.get('contact_email')),
                pick('contact_phone',candidate.get('contact_phone')),
                pick('application_url',candidate.get('application_url')),
                new_status,
                max(candidate['confidence'],row['confidence']),
                max(candidate['completeness'],row['completeness']),
                candidate['explanation'] if candidate['completeness']>=row['completeness'] else row['explanation'],
                json.dumps(merged_kw,ensure_ascii=False),
                json.dumps(merged_rules),
                timestamp(),timestamp(),run_id
            )
            db.execute('UPDATE opportunities SET title=?,category=?,subcategory=?,organisation=?,description=?,funding_amount_original=?,funding_amount_value=?,funding_amount_max_value=?,funding_amount_range_original=?,currency=?,eligibility=?,geographic_coverage=?,target_beneficiaries=?,application_process=?,required_documents_json=?,application_start_date=?,deadline_original=?,deadline_date=?,programme_duration=?,contact_email=?,contact_phone=?,application_url=?,status=?,confidence=?,completeness=?,explanation=?,matched_keywords_json=?,rule_ids_json=?,last_discovered_at=?,last_updated_at=?,last_run_id=? WHERE id=?',(*merged_fields,opp_id))
            if new_status!=previous:db.execute('INSERT INTO opportunity_status_history(opportunity_id,previous_status,status,evidence,run_id,changed_at) VALUES(?,?,?,?,?,?)',(opp_id,previous,new_status,candidate['status_evidence'] or 'No explicit current-availability evidence was extracted.',run_id,timestamp()))
        else:
            # Still fill in any previously missing key fields from this source.
            db.execute('UPDATE opportunities SET funding_amount_original=COALESCE(funding_amount_original,?),funding_amount_value=COALESCE(funding_amount_value,?),funding_amount_max_value=COALESCE(funding_amount_max_value,?),funding_amount_range_original=COALESCE(funding_amount_range_original,?),currency=COALESCE(currency,?),deadline_original=COALESCE(deadline_original,?),deadline_date=COALESCE(deadline_date,?),application_start_date=COALESCE(application_start_date,?),organisation=COALESCE(organisation,?),eligibility=COALESCE(eligibility,?),application_url=COALESCE(application_url,?),last_discovered_at=?,last_run_id=? WHERE id=?',(candidate.get('funding_amount_original'),candidate.get('funding_amount_value'),candidate.get('funding_amount_max_value'),candidate.get('funding_amount_range_original'),candidate.get('currency'),candidate.get('deadline_original'),candidate.get('deadline_date'),candidate.get('application_start_date'),candidate.get('organisation'),candidate.get('eligibility'),candidate.get('application_url'),timestamp(),run_id,opp_id))
        return opp_id
    now=timestamp()
    cur=db.execute('INSERT INTO opportunities(crawl_id,canonical_key,title,category,subcategory,organisation,description,funding_amount_original,funding_amount_value,funding_amount_max_value,funding_amount_range_original,currency,eligibility,geographic_coverage,target_beneficiaries,application_process,required_documents_json,application_start_date,deadline_original,deadline_date,programme_duration,contact_email,contact_phone,application_url,status,confidence,completeness,explanation,matched_keywords_json,rule_ids_json,first_discovered_at,last_discovered_at,last_updated_at,last_run_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(crawl_id,canonical,*fields[:28],now,now,now,run_id))
    db.execute('INSERT INTO opportunity_status_history(opportunity_id,previous_status,status,evidence,run_id,changed_at) VALUES(?,NULL,?,?,?,?)',(cur.lastrowid,candidate['status'],candidate['status_evidence'] or 'No explicit current-availability evidence was extracted.',run_id,timestamp()))
    return cur.lastrowid

def _index_opportunity(db,opp_id,crawl_id,candidate):
    row=db.execute('SELECT * FROM opportunities WHERE id=?',(opp_id,)).fetchone()
    sources=db.execute('SELECT group_concat(source_title||" "||coalesce(section_heading,"")," ") FROM opportunity_sources WHERE opportunity_id=?',(opp_id,)).fetchone()[0] or ''
    evidence=db.execute('SELECT group_concat(evidence_text," ") FROM opportunity_evidence WHERE opportunity_id=?',(opp_id,)).fetchone()[0] or ''
    body=' '.join(str(row[key] or '') for key in ('description','eligibility','application_process','geographic_coverage','target_beneficiaries','funding_amount_original'))+' '+sources+' '+evidence+' '+' '.join(candidate.get('matched_keywords',[]))
    db.execute('DELETE FROM opportunity_search WHERE opportunity_id=?',(str(opp_id),))
    db.execute('INSERT INTO opportunity_search(opportunity_id,crawl_id,category,status,title,body,organisation) VALUES(?,?,?,?,?,?,?)',(str(opp_id),crawl_id,row['category'],row['status'],row['title'],body,row['organisation'] or ''))

def _json(value):
    try:return json.loads(value) if value else None
    except (TypeError,json.JSONDecodeError):return None

def _plain(data):
    if isinstance(data,dict):return ' '.join([str(data.get('caption') or ''),str(data.get('label') or ''),_plain(data.get('cells') or data.get('rows') or data.get('items') or data.get('content') or '')])
    if isinstance(data,list):return ' | '.join(_plain(item) for item in data)
    if data is None:return ''
    if isinstance(data,(str,int,float)):return str(data)
    return ''

def _links(data):
    found=[]
    def visit(value):
        if isinstance(value,dict):
            if value.get('url') or value.get('uri'):found.append({'url':value.get('url') or value.get('uri'),'text':value.get('text') or value.get('label') or ''})
            for item in value.values():visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
    visit(data);return found
