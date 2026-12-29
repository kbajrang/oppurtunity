"""Build a source-backed knowledge graph from persisted crawl records only."""
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlsplit

from backend.app.database.store import timestamp

PAGE_CONTENT_TYPES={'heading','table','accordion','tab','tab_panel','menu','menu_link','inline_link'}
SECTION_TYPES={'accordion','tab','tab_panel'}

def _node_id(crawl_id,node_type,reference):
    digest=hashlib.sha256(f'{crawl_id}|{node_type}|{reference}'.encode()).hexdigest()[:32]
    return f'n_{digest}'

def _json(value):
    try:return json.loads(value) if value else {}
    except (TypeError,json.JSONDecodeError):return {}

def _text(value):
    if isinstance(value,dict):return ' '.join(str(v) for v in value.values() if isinstance(v,(str,int,float)))
    if isinstance(value,list):return ' · '.join(_text(v) for v in value)
    return str(value or '')

def _domain(url):
    try:return (urlsplit(url or '').hostname or '').lower()
    except ValueError:return ''

def _external(url,root_domain):
    host=_domain(url)
    return bool(host and root_domain and host!=root_domain and not host.endswith('.'+root_domain))

class GraphBuilder:
    def __init__(self,store):self.store=store

    def create_run(self,crawl_id):
        now=timestamp()
        with self.store.connect() as db:
            try:
                cur=db.execute('INSERT INTO graph_generation_runs(crawl_id,status,started_at) VALUES(?,?,?)',(crawl_id,'running',now))
                return cur.lastrowid
            except sqlite3.IntegrityError:return None

    def rebuild(self,crawl_id,run_id):
        try:
            with self.store.connect() as db:
                crawl=db.execute('SELECT * FROM crawls WHERE id=?',(crawl_id,)).fetchone()
                if not crawl:raise ValueError('Crawl not found.')
                nodes=[];edges=[];refs={};node_ids=set();edge_keys=set();root_domain=crawl['domain'].lower()
                def add_node(kind,ref,label,url=None,parent=None,related=None,description=None,status=None,metadata=None):
                    node_id=_node_id(crawl_id,kind,ref)
                    if node_id not in node_ids:
                        nodes.append({'id':node_id,'crawl_id':crawl_id,'node_type':kind,'label':str(label or kind),'source_url':url,'parent_id':parent,'related_entity_id':str(related) if related is not None else None,'description':description,'content_ref_type':ref.split(':',1)[0] if ':' in ref else None,'content_ref_id':ref.split(':',1)[1] if ':' in ref else ref,'status':status,'metadata_json':json.dumps(metadata or {},ensure_ascii=False,default=str),'updated_at':timestamp()})
                        node_ids.add(node_id)
                    return node_id
                def ref(kind,key,node_id):refs[(kind,str(key))]=node_id
                def edge(source,target,kind,origin_type,origin_id,source_url,method,explanation):
                    if not source or not target or source==target:return
                    key=(source,target,kind,origin_type,str(origin_id))
                    if key in edge_keys:return
                    edge_keys.add(key);edges.append({'crawl_id':crawl_id,'source_node_id':source,'target_node_id':target,'edge_type':kind,'origin_type':origin_type,'origin_id':str(origin_id),'relationship_method':method,'source_url':source_url,'explanation':explanation,'created_at':timestamp()})

                root=add_node('website',f'crawl:{crawl_id}',crawl['domain'],crawl['start_url'],description='Website root for this crawl.',status=crawl['status'],metadata={'start_url':crawl['start_url'],'crawl_status':crawl['status']})
                ref('website',crawl_id,root)
                pages=[dict(r) for r in db.execute('SELECT * FROM pages WHERE crawl_id=? ORDER BY depth,id',(crawl_id,)).fetchall()]
                pages_by_url={p['url']:p for p in pages};page_node={p['id']:_node_id(crawl_id,'page',f'page:{p["id"]}') for p in pages}
                for page in pages:
                    label=page.get('title') or (urlsplit(page['url']).path.strip('/') or page['url'])
                    parent=pages_by_url.get(page.get('parent_url'))
                    page_node[page['id']]=add_node('page',f'page:{page["id"]}',label,page['url'],page_node.get(parent['id']) if parent else root,related=page['id'],description=None,status=page['state'],metadata={'title':page.get('title'),'http_status':page.get('status_code'),'content_type':page.get('content_type'),'depth':page.get('depth'),'language':page.get('language'),'canonical_url':page.get('canonical_url'),'is_internal':bool(page.get('is_internal')),'parent_url':page.get('parent_url')})
                    ref('page',page['id'],page_node[page['id']])
                for page in pages:
                    node=page_node[page['id']];parent=pages_by_url.get(page.get('parent_url'))
                    if parent:edge(page_node[parent['id']],node,'PARENT_OF','pages',page['id'],page['url'],'stored_parent_url','The crawler recorded this URL as the page parent.')
                    else:edge(root,node,'PARENT_OF','pages',page['id'],page['url'],'crawl_entry','This page has no recorded parent page in the crawl.')

                content=[dict(r) for r in db.execute('SELECT c.*,p.url page_url,p.title page_title FROM content_items c JOIN pages p ON p.id=c.page_id WHERE c.crawl_id=? ORDER BY c.id',(crawl_id,)).fetchall()]
                content_by_id={r['id']:r for r in content};content_node={}
                for item in content:
                    kind=item['content_type']
                    if kind not in PAGE_CONTENT_TYPES:continue
                    data=_json(item.get('data_json'));page_id=item['page_id'];parent_node=page_node.get(page_id)
                    if kind in ('heading','table','accordion','tab','tab_panel'):
                        node_type='heading' if kind=='heading' else 'table' if kind=='table' else 'section'
                        label=item.get('heading') or data.get('caption') or data.get('label') or (item.get('content_text') or kind).strip()[:120]
                        actual_parent=refs.get(('content',str(item.get('parent_content_id'))),parent_node)
                        description=(item.get('content_text') or '')[:500] if node_type=='section' else None
                        node=add_node(node_type,f'content:{item["id"]}',label,item.get('source_anchor') or item['page_url'],actual_parent,item['id'],description,None,{'content_type':kind,'page_id':page_id,'dom_id':item.get('dom_id'),'selector':item.get('selector'),'section_heading':item.get('section_heading'),'extraction_method':item.get('extraction_method'),'page_title':item.get('page_title')})
                        content_node[item['id']]=node;ref('content',item['id'],node)
                        edge(actual_parent,node,'PARENT_OF' if item.get('parent_content_id') else 'CONTAINS','content_items',item['id'],item.get('source_anchor') or item['page_url'],'extracted_parent','The extraction record preserves this heading or section parent.')
                    elif kind in ('menu','menu_link'):
                        label=data.get('label') or item.get('content_text') or 'Navigation link'
                        node=add_node('navigation',f'content:{item["id"]}',label,item['page_url'],parent_node,item['id'],None,None,{'menu_type':kind,'page_id':page_id,'selector':item.get('selector'),'extraction_method':item.get('extraction_method')})
                        content_node[item['id']]=node;ref('content',item['id'],node)
                        edge(parent_node,node,'CONTAINS','content_items',item['id'],item['page_url'],'extracted_navigation','The HTML extractor identified this menu or navigation link.')
                    if kind in ('menu_link','inline_link'):
                        target=(data.get('url') or item.get('original_link') or '')
                        if target in pages_by_url:
                            edge(content_node.get(item['id'],parent_node),page_node[pages_by_url[target]['id']],'LINKS_TO','content_items',item['id'],item['page_url'],'extracted_href','The extracted link href resolves to a page in this crawl.')
                        elif _external(target,root_domain):
                            ext=refs.get(('external',target)) or add_node('external_reference',f'external:{target}',data.get('label') or target,target,None,item['id'],None,None,{'href':target})
                            ref('external',target,ext)
                            edge(content_node.get(item['id'],parent_node),ext,'LINKS_TO','content_items',item['id'],item['page_url'],'extracted_href','The extracted href points outside the configured website domain.')

                # Inline links are represented by their source record rather than
                # by copying page content into graph nodes.
                documents=[dict(r) for r in db.execute('SELECT d.*,m.title,m.author,m.creation_date,m.page_count,m.sheet_count,m.slide_count,m.metadata_json FROM documents d LEFT JOIN document_metadata m ON m.document_id=d.id WHERE d.crawl_id=? ORDER BY d.id',(crawl_id,)).fetchall()]
                doc_node={}
                for doc in documents:
                    label=doc.get('title') or doc['filename'];meta=_json(doc.get('metadata_json'))
                    parent_page=pages_by_url.get(doc.get('source_page'))
                    doc_node[doc['id']]=add_node('document',f'document:{doc["id"]}',label,doc['url'],page_node.get(parent_page['id']) if parent_page else None,related=doc['id'],description=None,status=doc['extraction_status'],metadata={'filename':doc['filename'],'file_type':doc['file_type'],'content_length':doc['content_length'],'source_page':doc['source_page'],'page_count':doc.get('page_count'),'sheet_count':doc.get('sheet_count'),'slide_count':doc.get('slide_count'),'author':doc.get('author'),'creation_date':doc.get('creation_date'),'duplicate_of_id':doc.get('duplicate_of_id'),'metadata':meta})
                    ref('document',doc['id'],doc_node[doc['id']])
                    parent=pages_by_url.get(doc.get('source_page'))
                    if parent:edge(page_node[parent['id']],doc_node[doc['id']],'LINKS_TO','documents',doc['id'],doc['source_page'],'discovered_document_source_page','The crawler recorded this document as linked from the source webpage.')
                doc_pages=db.execute('SELECT dp.*,d.url document_url,d.file_type,d.filename FROM document_pages dp JOIN documents d ON d.id=dp.document_id WHERE d.crawl_id=? ORDER BY dp.document_id,dp.page_number',(crawl_id,)).fetchall()
                pdf_page_node={}
                for row in doc_pages:
                    d=dict(row)
                    if d['file_type']!='pdf':continue
                    key=f'{d["document_id"]}:{d["page_number"]}'
                    node=add_node('pdf_page',f'document_page:{key}',f'Page {d["page_number"]}',f'{d["document_url"]}#page={d["page_number"]}',doc_node.get(d['document_id']),d['document_id'],None,None,{'page_number':d['page_number'],'extraction_method':d['extraction_method'],'ocr_confidence':d['ocr_confidence']})
                    pdf_page_node[key]=node;ref('document_page',key,node)
                    edge(doc_node.get(d['document_id']),node,'CONTAINS','document_pages',d['id'],d['document_url'],'document_page_number','PyMuPDF or OCR stored this content for the numbered PDF page.')
                sheets=db.execute('SELECT ss.*,d.url document_url FROM spreadsheet_sheets ss JOIN documents d ON d.id=ss.document_id WHERE d.crawl_id=? ORDER BY ss.document_id,ss.position',(crawl_id,)).fetchall()
                sheet_node={}
                for row in sheets:
                    s=dict(row);label=s['sheet_name'];node=add_node('excel_sheet',f'sheet:{s["id"]}',label,s['document_url'],doc_node.get(s['document_id']),s['document_id'],None,None,{'sheet_id':s['id'],'position':s['position'],'rows':s['max_row'],'columns':s['max_column'],'hidden':bool(s['hidden']),'merged_cells':_json(s['merged_cells_json'])})
                    sheet_node[s['id']]=node;ref('sheet',s['id'],node)
                    edge(doc_node.get(s['document_id']),node,'CONTAINS','spreadsheet_sheets',s['id'],s['document_url'],'workbook_sheet_record','The workbook extraction stored this sheet and its dimensions.')
                slide_rows=db.execute('SELECT DISTINCT dc.document_id,dc.slide_number,d.url document_url FROM document_content dc JOIN documents d ON d.id=dc.document_id WHERE d.crawl_id=? AND dc.slide_number IS NOT NULL ORDER BY dc.document_id,dc.slide_number',(crawl_id,)).fetchall()
                slide_node={}
                for row in slide_rows:
                    s=dict(row);key=f'{s["document_id"]}:{s["slide_number"]}';node=add_node('presentation_slide',f'slide:{key}',f'Slide {s["slide_number"]}',s['document_url'],doc_node.get(s['document_id']),s['document_id'],None,None,{'slide_number':s['slide_number']})
                    slide_node[key]=node;ref('slide',key,node)
                    edge(doc_node.get(s['document_id']),node,'CONTAINS','document_content',f'{s["document_id"]}:{s["slide_number"]}',s['document_url'],'slide_number','Extracted presentation content retains this slide number.')
                tables=db.execute('SELECT dt.*,d.url document_url,d.file_type FROM document_tables dt JOIN documents d ON d.id=dt.document_id WHERE d.crawl_id=? ORDER BY dt.id',(crawl_id,)).fetchall()
                sheet_id_by_key={(dict(r)['document_id'],dict(r)['sheet_name']):dict(r)['id'] for r in sheets}
                for row in tables:
                    t=dict(row);parent=doc_node.get(t['document_id'])
                    if t.get('page_number'):parent=pdf_page_node.get(f'{t["document_id"]}:{t["page_number"]}',parent)
                    if t.get('sheet_name'):
                        sid=sheet_id_by_key.get((t['document_id'],t['sheet_name']))
                        if sid:parent=sheet_node.get(sid,parent)
                    label=t.get('caption') or 'Extracted table'
                    node=add_node('table',f'document_table:{t["id"]}',label,t['document_url'],parent,t['document_id'],None,None,{'document_id':t['document_id'],'page_number':t.get('page_number'),'sheet_name':t.get('sheet_name'),'slide_number':t.get('slide_number')})
                    ref('document_table',t['id'],node)
                    edge(parent,node,'CONTAINS','document_tables',t['id'],t['document_url'],'document_table_location','The document extractor stored this table at the recorded document location.')

                opportunities=[dict(r) for r in db.execute('SELECT o.*,(SELECT s.source_url FROM opportunity_sources s WHERE s.opportunity_id=o.id ORDER BY s.id LIMIT 1) source_url FROM opportunities o WHERE o.crawl_id=? ORDER BY o.id',(crawl_id,)).fetchall()]
                opp_node={}
                for opp in opportunities:
                    oid=opp['id'];node=add_node('opportunity',f'opportunity:{oid}',opp['title'],opp.get('source_url'),related=oid,description=opp.get('description'),status=opp['status'],metadata={'category':opp['category'],'subcategory':opp.get('subcategory'),'organisation':opp.get('organisation'),'deadline':opp.get('deadline_original'),'funding_amount':opp.get('funding_amount_original'),'confidence':opp.get('confidence'),'completeness':opp.get('completeness')})
                    opp_node[oid]=node;ref('opportunity',oid,node)
                opp_by_id={o['id']:o for o in opportunities}
                opp_sources=db.execute('SELECT * FROM opportunity_sources WHERE crawl_id=? ORDER BY id',(crawl_id,)).fetchall()
                for row in opp_sources:
                    s=dict(row);source_node=None
                    if s.get('html_content_id'):
                        content_row=content_by_id.get(s['html_content_id'])
                        if content_row:source_node=content_node.get(content_row['id'],page_node.get(content_row['page_id']))
                    if not source_node and s.get('document_content_id'):
                        dc=db.execute('SELECT * FROM document_content WHERE id=?',(s['document_content_id'],)).fetchone()
                        if dc:
                            d=dict(dc)
                            if d.get('page_number'):source_node=pdf_page_node.get(f'{d["document_id"]}:{d["page_number"]}')
                            elif d.get('sheet_name'):
                                sid=sheet_id_by_key.get((d['document_id'],d['sheet_name']))
                                source_node=sheet_node.get(sid) if sid else doc_node.get(d['document_id'])
                            elif d.get('slide_number'):source_node=slide_node.get(f'{d["document_id"]}:{d["slide_number"]}')
                            else:source_node=doc_node.get(d['document_id'])
                    if not source_node and s.get('document_id'):source_node=doc_node.get(s['document_id'])
                    if not source_node:
                        pg=pages_by_url.get(s.get('parent_page_url'));source_node=page_node.get(pg['id']) if pg else None
                    edge(source_node,opp_node.get(s['opportunity_id']),'ANNOUNCES','opportunity_sources',s['id'],s.get('source_url'),'opportunity_source_record','A stored discovery source links this page or document to the detected opportunity.')
                evidence_rows=db.execute('SELECT e.*,s.source_url,s.parent_page_url,s.source_title,s.source_location,s.section_heading,s.document_type,s.opportunity_id FROM opportunity_evidence e JOIN opportunity_sources s ON s.id=e.source_id WHERE s.crawl_id=? ORDER BY e.id',(crawl_id,)).fetchall()
                for row in evidence_rows:
                    e=dict(row);eid=e['id'];node=add_node('evidence',f'evidence:{eid}',f'{e["field_name"].replace("_"," ").title()} evidence',e.get('source_url'),related=e['opportunity_id'],description=e['evidence_text'][:500],metadata={'field_name':e['field_name'],'source_location':e.get('source_location'),'section_heading':e.get('section_heading'),'document_type':e.get('document_type'),'matched_keywords':_json(e.get('matched_keywords_json')),'rule_ids':_json(e.get('rule_ids_json')),'content_id':e.get('content_id'),'document_content_id':e.get('document_content_id')})
                    ref('evidence',eid,node)
                    edge(opp_node.get(e['opportunity_id']),node,'HAS_EVIDENCE','opportunity_evidence',eid,e.get('source_url'),'evidence_foreign_key','This exact stored evidence record supports the opportunity.')
                    source_node=None
                    if e.get('content_id'):
                        content_row=content_by_id.get(e['content_id'])
                        if content_row:source_node=content_node.get(content_row['id'],page_node.get(content_row['page_id']))
                    if not source_node and e.get('document_content_id'):
                        dc=db.execute('SELECT * FROM document_content WHERE id=?',(e['document_content_id'],)).fetchone()
                        if dc:
                            d=dict(dc);source_node=pdf_page_node.get(f'{d["document_id"]}:{d["page_number"]}') if d.get('page_number') else slide_node.get(f'{d["document_id"]}:{d["slide_number"]}') if d.get('slide_number') else doc_node.get(d['document_id'])
                            if d.get('sheet_name'):
                                sid=sheet_id_by_key.get((d['document_id'],d['sheet_name']))
                                if sid:source_node=sheet_node.get(sid,source_node)
                    if not source_node:
                        pg=pages_by_url.get(e.get('parent_page_url'));source_node=page_node.get(pg['id']) if pg else None
                    edge(node,source_node,'EXTRACTED_FROM','opportunity_evidence',eid,e.get('source_url'),'evidence_source_reference','The evidence record keeps the source URL and extracted content reference.')
                org_evidence=db.execute("SELECT e.*,s.source_url,s.opportunity_id FROM opportunity_evidence e JOIN opportunity_sources s ON s.id=e.source_id WHERE s.crawl_id=? AND e.field_name='organisation' ORDER BY e.id",(crawl_id,)).fetchall()
                org_nodes={}
                for row in org_evidence:
                    e=dict(row);opp=opp_by_id.get(e['opportunity_id'])
                    if not opp or not opp.get('organisation'):continue
                    name=' '.join(opp['organisation'].casefold().split());node=org_nodes.get(name)
                    if not node:
                        node=add_node('organisation',f'organisation:{name}',opp['organisation'],e.get('source_url'),description=None,metadata={'evidence_backed':True});org_nodes[name]=node
                    edge(node,opp_node.get(opp['id']),'PROVIDED_BY','opportunity_evidence',e['id'],e.get('source_url'),'organisation_evidence','The opportunity record stores this provider name with an exact supporting evidence row.')

                db.execute('DELETE FROM graph_node_search WHERE crawl_id=?',(crawl_id,))
                db.execute('DELETE FROM graph_nodes WHERE crawl_id=?',(crawl_id,))
                for node in nodes:
                    db.execute('INSERT INTO graph_nodes(id,crawl_id,node_type,label,source_url,parent_id,related_entity_id,description,content_ref_type,content_ref_id,status,metadata_json,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',tuple(node[k] for k in ('id','crawl_id','node_type','label','source_url','parent_id','related_entity_id','description','content_ref_type','content_ref_id','status','metadata_json','updated_at')))
                    meta=_json(node.get('metadata_json'))
                    extra=' '.join(str(meta.get(k) or '') for k in ('organisation','category','subcategory','filename','section_heading'))
                    body=' '.join(part for part in (node.get('description') or '',node.get('source_url') or '',extra) if part)
                    db.execute('INSERT INTO graph_node_search(node_id,crawl_id,node_type,label,body) VALUES(?,?,?,?,?)',(node['id'],crawl_id,node['node_type'],node['label'],body))
                for item in edges:
                    db.execute('INSERT INTO graph_edges(crawl_id,source_node_id,target_node_id,edge_type,origin_type,origin_id,relationship_method,source_url,explanation,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',(item['crawl_id'],item['source_node_id'],item['target_node_id'],item['edge_type'],item['origin_type'],item['origin_id'],item['relationship_method'],item['source_url'],item['explanation'],item['created_at']))
                db.execute('UPDATE graph_generation_runs SET status="complete",finished_at=?,node_count=?,edge_count=?,error=NULL WHERE id=?',(timestamp(),len(nodes),len(edges),run_id))
                self.store.activity(db,crawl_id,'info',f'Website map rebuilt from stored records: {len(nodes)} nodes and {len(edges)} verified relationships.')
            return {'crawl_id':crawl_id,'run_id':run_id,'status':'complete','node_count':len(nodes),'edge_count':len(edges)}
        except Exception as exc:
            with self.store.connect() as db:
                db.execute('UPDATE graph_generation_runs SET status="failed",finished_at=?,error=? WHERE id=?',(timestamp(),str(exc)[:2000],run_id))
                self.store.activity(db,crawl_id,'error',f'Website map rebuild failed: {str(exc)[:300]}')
            raise


def node_query(store,crawl_id,node_id):
    with store.connect() as db:
        row=db.execute('SELECT * FROM graph_nodes WHERE crawl_id=? AND id=?',(crawl_id,node_id)).fetchone()
        if not row:return None
        item=dict(row);item['metadata']=_json(item.pop('metadata_json'))
        if item.get('parent_id'):
            parent=db.execute('SELECT id,node_type,label,source_url FROM graph_nodes WHERE id=?',(item['parent_id'],)).fetchone();item['parent']=dict(parent) if parent else None
        else:item['parent']=None
        item['connected_count']=db.execute('SELECT COUNT(*) FROM graph_edges WHERE crawl_id=? AND (source_node_id=? OR target_node_id=?)',(crawl_id,node_id,node_id)).fetchone()[0]
        return item


def get_nodes(store,crawl_id,node_type=None,parent_id=None,query=None,limit=100,offset=0):
    clauses=['n.crawl_id=?'];params=[crawl_id]
    if node_type:clauses.append('n.node_type=?');params.append(node_type)
    if parent_id is not None:clauses.append('n.parent_id=?');params.append(parent_id)
    if query:
        terms=[x for x in re.findall(r'[\w@.+-]+',query) if x]
        if not terms:return {'items':[],'total':0,'limit':limit,'offset':offset}
        match=' AND '.join('"'+x.replace('"','""')+'"*' for x in terms)
        clauses.append('n.id IN (SELECT node_id FROM graph_node_search WHERE graph_node_search MATCH ?)');params.append(match)
    where=' WHERE '+' AND '.join(clauses)
    with store.connect() as db:
        total=db.execute('SELECT COUNT(*) FROM graph_nodes n'+where,params).fetchone()[0]
        rows=db.execute('SELECT n.* FROM graph_nodes n'+where+' ORDER BY CASE n.node_type WHEN "website" THEN 0 WHEN "page" THEN 1 ELSE 2 END,n.label COLLATE NOCASE,n.id LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
    return {'items':[_decode_node(r) for r in rows],'total':total,'limit':limit,'offset':offset}


def _decode_node(row):
    item=dict(row)
    item['metadata']=_json(item.pop('metadata_json'))
    return item


def get_edges(store,crawl_id,edge_type=None,node_id=None,limit=300,offset=0):
    clauses=['crawl_id=?'];params=[crawl_id]
    if edge_type:clauses.append('edge_type=?');params.append(edge_type)
    if node_id:clauses.append('(source_node_id=? OR target_node_id=?)');params.extend([node_id,node_id])
    where=' WHERE '+' AND '.join(clauses)
    with store.connect() as db:
        total=db.execute('SELECT COUNT(*) FROM graph_edges'+where,params).fetchone()[0]
        edge_where=where.replace('crawl_id=?','e.crawl_id=?').replace('edge_type=?','e.edge_type=?').replace('(source_node_id=? OR target_node_id=?)','(e.source_node_id=? OR e.target_node_id=?)')
        rows=db.execute('SELECT e.*,s.label source_label,s.node_type source_type,t.label target_label,t.node_type target_type FROM graph_edges e JOIN graph_nodes s ON s.id=e.source_node_id JOIN graph_nodes t ON t.id=e.target_node_id'+edge_where+' ORDER BY e.id LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
    return {'items':[dict(r) for r in rows],'total':total,'limit':limit,'offset':offset}


def neighborhood(store,crawl_id,node_id,depth=1,node_type=None,edge_type=None,limit=200):
    with store.connect() as db:
        if not db.execute('SELECT id FROM graph_nodes WHERE crawl_id=? AND id=?',(crawl_id,node_id)).fetchone():return None
        visited={node_id};frontier={node_id};all_edges=[]
        for _ in range(max(1,min(depth,4))):
            if not frontier:break
            marks=','.join('?' for _ in frontier);args=list(frontier)+list(frontier)
            clause=f'(source_node_id IN ({marks}) OR target_node_id IN ({marks})) AND crawl_id=?';args.append(crawl_id)
            if edge_type:clause+=' AND edge_type=?';args.append(edge_type)
            rows=db.execute('SELECT * FROM graph_edges WHERE '+clause+' ORDER BY id LIMIT ?',( *args,limit)).fetchall()
            next_frontier=set()
            for row in rows:
                e=dict(row);all_edges.append(e);other=e['target_node_id'] if e['source_node_id'] in frontier else e['source_node_id']
                if other not in visited and len(visited)<limit:
                    visited.add(other);next_frontier.add(other)
            frontier=next_frontier
        if node_type:
            permitted={r['id'] for r in db.execute('SELECT id FROM graph_nodes WHERE crawl_id=? AND node_type=?',(crawl_id,node_type)).fetchall()}
            visited={node_id}|(visited&permitted)
        node_marks=','.join('?' for _ in visited)
        nodes=db.execute(f'SELECT * FROM graph_nodes WHERE crawl_id=? AND id IN ({node_marks})',(crawl_id,*visited)).fetchall()
        edges=[e for e in {r['id']:r for r in all_edges}.values() if e['source_node_id'] in visited and e['target_node_id'] in visited and (not edge_type or e['edge_type']==edge_type)]
    return {'nodes':[_decode_node(r) for r in nodes],'edges':edges,'center_id':node_id,'depth':depth,'truncated':len(visited)>=limit}


def initial_graph(store,crawl_id,view='hierarchy',limit=150,node_type=None,edge_type=None):
    root_rows=get_nodes(store,crawl_id,'website',limit=1)['items']
    if not root_rows:return {'nodes':[],'edges':[],'view':view,'truncated':False}
    root=root_rows[0];root_id=root['id']
    if view=='opportunities':
        with store.connect() as db:
            ids=[r['id'] for r in db.execute('SELECT id FROM graph_nodes WHERE crawl_id=? AND node_type="opportunity" ORDER BY label LIMIT ?',(crawl_id,max(1,min(limit//3,100)))).fetchall()]
        collected=set();edges=[]
        for oid in ids:
            result=neighborhood(store,crawl_id,oid,1,node_type=node_type,edge_type=edge_type,limit=limit)
            if result:
                collected.update(n['id'] for n in result['nodes']);edges.extend(result['edges'])
    elif view=='relationships':
        result=neighborhood(store,crawl_id,root_id,2,node_type=node_type,edge_type=edge_type,limit=limit)
        collected={n['id'] for n in result['nodes']} if result else {root_id};edges=result['edges'] if result else []
        with store.connect() as db:
            extra=db.execute('SELECT id FROM graph_nodes WHERE crawl_id=? AND node_type IN ("opportunity","organisation") ORDER BY node_type,label LIMIT ?',(crawl_id,max(1,limit-len(collected)))).fetchall()
        for row in extra:
            expansion=neighborhood(store,crawl_id,row['id'],1,node_type=node_type,edge_type=edge_type,limit=max(1,limit-len(collected)))
            if expansion:collected.update(n['id'] for n in expansion['nodes']);edges.extend(expansion['edges'])
    else:
        expansion=neighborhood(store,crawl_id,root_id,2,node_type=node_type,edge_type=edge_type,limit=limit)
        collected={n['id'] for n in expansion['nodes']} if expansion else {root_id};edges=expansion['edges'] if expansion else []
        edges=[e for e in edges if e['edge_type'] in ('PARENT_OF','CONTAINS')]
    with store.connect() as db:
        if collected:
            marks=','.join('?' for _ in collected)
            rows=db.execute(f'SELECT * FROM graph_nodes WHERE crawl_id=? AND id IN ({marks})',(crawl_id,*collected)).fetchall()
        else:rows=[]
    nodes=[_decode_node(r) for r in rows]
    if view=='opportunities':nodes=[n for n in nodes if n['node_type']!='website']
    if node_type:nodes=[n for n in nodes if n['node_type']==node_type or (view!='opportunities' and n['id']==root_id)]
    valid={n['id'] for n in nodes};dedup={e['id']:e for e in edges if e['source_node_id'] in valid and e['target_node_id'] in valid and (not edge_type or e['edge_type']==edge_type)}
    return {'nodes':nodes,'edges':list(dedup.values()),'view':view,'truncated':len(collected)>=limit}
