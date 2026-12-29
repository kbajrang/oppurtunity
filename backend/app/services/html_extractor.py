from __future__ import annotations
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
from lxml import html, etree

EMAIL_RE=re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')
PHONE_RE=re.compile(r'(?<!\w)(?:\+?\d[\d .()/-]{7,}\d)(?!\w)')
DATE_RE=re.compile(r'\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4})\b',re.I)

def clean_text(node):
    return ' '.join(' '.join(node.itertext()).split())

def safe_link(base_url,href):
    if not href:return None
    target=urljoin(base_url,href.strip())
    scheme=urlsplit(target).scheme.lower()
    if scheme in ('http','https','mailto','tel'):return target
    return None

def by_id(root,value):
    return root.xpath('//*[@id=$target]',target=value) if value else []

def by_labelledby(root,value):
    return root.xpath('//*[@aria-labelledby=$target]',target=value) if value else []

def selector_for(node):
    dom_id=node.get('id')
    if dom_id:return '#'+dom_id
    try:return node.getroottree().getpath(node)
    except Exception:return None

def anchor_for(url,node):
    dom_id=node.get('id')
    return f'{urlsplit(url).scheme}://{urlsplit(url).netloc}{urlsplit(url).path}#{dom_id}' if dom_id else None

def extract_table(table,base_url):
    rows=[]
    for tr in table.xpath('./thead/tr | ./tbody/tr | ./tfoot/tr | ./tr'):
        cells=[]
        for cell in tr.xpath('./th | ./td'):
            cells.append({'text':clean_text(cell),'tag':cell.tag.lower(),'headers':cell.get('headers','').split(),
                'links':[{'text':clean_text(a),'url':urljoin(base_url,a.get('href'))} for a in cell.xpath('.//a[@href]')],
                'nested_tables':[extract_table(t,base_url) for t in cell.xpath('./table | .//table[not(ancestor::table)]') if t is not table]})
        if cells:rows.append(cells)
    headers=[]
    for tr in table.xpath('./thead/tr'):
        headers.append([clean_text(c) for c in tr.xpath('./th|./td')])
    if not headers and rows and any(c['tag']=='th' for c in rows[0]):headers=[ [c['text'] for c in rows[0]] ]
    caption=clean_text(table.xpath('./caption')[0]) if table.xpath('./caption') else None
    return {'caption':caption,'headers':headers,'rows':rows,'row_count':len(rows),'column_count':max((len(r) for r in rows),default=0)}

class HtmlExtractor:
    def parse(self,body:bytes,url:str,page_title:str|None=None):
        root=html.fromstring(body,base_url=url)
        for bad in root.xpath('//script|//style|//noscript|//template'):
            bad.drop_tree()
        title=page_title or (clean_text(root.xpath('//title')[0]) if root.xpath('//title') else None)
        meta=lambda name: next((m.get('content','').strip() for m in root.xpath('//meta[@name]') if (m.get('name') or '').lower()==name),None)
        canonical=root.xpath('//link[contains(concat(" ",normalize-space(@rel)," ")," canonical ")]/@href')
        language=root.xpath('//html/@lang')
        breadcrumbs=[]
        for node in root.xpath('//*[@aria-label="breadcrumb" or contains(concat(" ",normalize-space(@class)," ")," breadcrumb ")]'):
            breadcrumbs.extend(clean_text(n) for n in node.xpath('.//a|.//li|.//*[@aria-current]') if clean_text(n))
        breadcrumbs=list(dict.fromkeys(breadcrumbs))
        items=[];node_to_item={};current_heading=None
        def add(kind,node,text=None,heading=None,data=None,link=None,parent=None):
            text=clean_text(node) if text is None and node is not None else (text or '')
            if not text and not data:return None
            selector=selector_for(node) if node is not None else None
            dedupe=hashlib.sha256(f'{kind}|{selector}|{text}|{json.dumps(data,sort_keys=True,ensure_ascii=False) if data else ""}'.encode()).hexdigest()
            index=len(items);items.append({'index':index,'parent_index':parent,'type':kind,'text':text,'heading':heading,'data':data,'selector':selector,'dom_id':node.get('id') if node is not None else None,'anchor':anchor_for(url,node) if node is not None else None,'original_link':link,'dedupe_key':dedupe})
            if node is not None:node_to_item[node]=index
            return index
        # Metadata, hierarchy and page structure
        heading_stack=[]
        for h in root.xpath('//h1|//h2|//h3|//h4|//h5|//h6'):
            level=int(h.tag[1])
            while heading_stack and heading_stack[-1][0]>=level:heading_stack.pop()
            parent_heading_index=heading_stack[-1][1] if heading_stack else None
            current_heading=add('heading',h,data={'level':level},heading=clean_text(h),parent=parent_heading_index)
            if current_heading is not None:heading_stack.append((level,current_heading))
        for node in root.xpath('//p|//blockquote|//ul|//ol|//table|//details|//*[@role="tab"]|//a[@data-toggle="tab" or @data-bs-toggle="tab"]|//*[@role="menuitem"]|//nav//a[@href]|//iframe[@src]|//select'):
            tag=node.tag.lower() if isinstance(node.tag,str) else ''
            parent_heading=None
            preceding=node.xpath('preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6][1]')
            parent_heading_index=None
            if preceding:
                parent_heading=clean_text(preceding[0]);parent_heading_index=node_to_item.get(preceding[0])
            if tag in ('p','blockquote','ul','ol'):
                if node.xpath('ancestor::table|ancestor::details|ancestor::*[@role="tabpanel"]'):continue
                if node.xpath('ancestor::nav') and tag=='p':continue
                kind={'p':'paragraph','blockquote':'blockquote','ul':'list','ol':'list'}[tag]
                if kind=='list':
                    data={'ordered':tag=='ol','items':[clean_text(li) for li in node.xpath('./li')], 'links':[{'text':clean_text(a),'url':urljoin(url,a.get('href'))} for a in node.xpath('.//a[@href]')]}
                else:data=None
                add(kind,node,heading=parent_heading,data=data,parent=parent_heading_index)
            elif tag=='table':
                # Persist only outer tables; nested table JSON remains attached to its parent cell.
                if node.xpath('ancestor::table'):continue
                add('table',node,heading=parent_heading,data=extract_table(node,url),parent=parent_heading_index)
            elif tag=='details':
                summary=node.xpath('./summary[1]');label=clean_text(summary[0]) if summary else None
                add('accordion',node,heading=parent_heading,data={'label':label,'content':clean_text(node),'expanded':True},parent=parent_heading_index)
            elif node.get('role')=='tab' or node.get('data-toggle')=='tab' or node.get('data-bs-toggle')=='tab':
                panel_id=node.get('aria-controls') or (node.get('href','').lstrip('#'))
                panels=by_id(root,panel_id)
                content=clean_text(panels[0]) if panels else ''
                add('tab',node,text=' '.join(part for part in (clean_text(node),content) if part),heading=parent_heading,data={'panel_id':panel_id,'content':content,'selected':node.get('aria-selected')=='true'},parent=parent_heading_index)
            elif tag=='a':
                href=safe_link(url,node.get('href'))
                if href:add('menu_link',node,heading=parent_heading,data={'label':clean_text(node),'url':href},link=href,parent=parent_heading_index)
            elif tag=='iframe':
                src=safe_link(url,node.get('src'))
                if src:add('embedded_resource',node,heading=parent_heading,data={'title':node.get('title'),'url':src},link=src,parent=parent_heading_index)
            elif tag=='select':
                options=[{'label':clean_text(option),'value':option.get('value'),'selected':option.get('selected') is not None} for option in node.xpath('./option')]
                add('menu',node,heading=parent_heading,data={'label':node.get('aria-label') or node.get('name'),'options':options},parent=parent_heading_index)
            elif node.get('role')=='menuitem':
                href=safe_link(url,node.get('href'))
                add('menu_link',node,heading=parent_heading,data={'label':clean_text(node),'url':href},link=href,parent=parent_heading_index)
        for node in root.xpath('//a[@href and not(ancestor::nav) and not(ancestor::table)]'):
            href=node.get('href')
            if href and not href.strip().lower().startswith(('mailto:','tel:')):
                safe=safe_link(url,href)
                if not safe:continue
                preceding=node.xpath('preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6][1]')
                parent_heading=clean_text(preceding[0]) if preceding else None
                parent_heading_index=node_to_item.get(preceding[0]) if preceding else None
                add('inline_link',node,heading=parent_heading,data={'label':clean_text(node),'url':safe},link=safe,parent=parent_heading_index)
        # Generic accordion patterns and ARIA panels, without clicking arbitrary controls.
        for node in root.xpath('//*[@aria-expanded="true" or @aria-expanded="false"] | //*[(contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"accordion") or contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"collapse") or contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"faq")) and not(self::details)]'):
            if node in node_to_item or not clean_text(node):continue
            label=node.get('aria-label') or node.get('aria-labelledby') or clean_text(node.xpath('./*[self::h2 or self::h3 or self::h4 or self::button][1]')[0]) if node.xpath('./*[self::h2 or self::h3 or self::h4 or self::button]') else clean_text(node)
            panel_id=node.get('aria-controls');panels=by_id(root,panel_id)
            if not panels and node.get('id'):panels=by_labelledby(root,node.get('id'))
            associated=clean_text(panels[0]) if panels else clean_text(node.getnext()) if node.getnext() is not None else ''
            content=' '.join(part for part in (clean_text(node),associated) if part)
            add('accordion',node,text=content,heading=label,data={'label':label,'content':content,'expanded':node.get('aria-expanded')=='true'})
        # Other selectable content regions (including unselected tabs) not linked by explicit role=tab.
        for node in root.xpath('//*[@role="tabpanel"]|//*[contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"tab-pane") or contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"tabpanel")]'):
            if node in node_to_item or not clean_text(node):continue
            add('tab_panel',node,heading=node.get('aria-labelledby'),data={'label':node.get('aria-label') or node.get('aria-labelledby'),'content':clean_text(node)})
        # Contacts and highlighted text retain section and element traceability.
        for node in root.xpath('//a[starts-with(translate(@href,"MAILTO","mailto"),"mailto:")]'):
            add('email',node,text=node.get('href','').split(':',1)[-1],heading=None,data={'email':node.get('href','').split(':',1)[-1]},link=node.get('href'))
        full_text=clean_text(root)
        for match in EMAIL_RE.findall(full_text):add('email',None,text=match,data={'email':match})
        for match in dict.fromkeys(PHONE_RE.findall(full_text)):add('phone',None,text=match,data={'phone':match})
        for match in dict.fromkeys(DATE_RE.findall(full_text)):add('date',None,text=match,data={'date_text':match})
        for node in root.xpath('//address|//*[@itemtype="https://schema.org/PostalAddress" or @itemtype="http://schema.org/PostalAddress"]'):
            if clean_text(node):add('address',node,data={'address':clean_text(node)})
        for node in root.xpath('//strong|//b|//mark|//*[@class and (contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"highlight") or contains(translate(@class,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),"important"))]'):
            if clean_text(node):add('highlight',node)
        return {'meta':{'title':title,'description':meta('description'),'keywords':meta('keywords'),'url':url,'canonical_url':urljoin(url,canonical[0]) if canonical else None,'language':language[0] if language else None,'headings':[{'level':int(n.tag[1]),'text':clean_text(n),'id':n.get('id')} for n in root.xpath('//h1|//h2|//h3|//h4|//h5|//h6')],'breadcrumbs':breadcrumbs},'items':items}

def persist_extraction(store,crawl_id,page_id,source_url,result,method='static_html'):
    extracted_at=datetime.now(timezone.utc).isoformat()
    with store.connect() as db:
        old_ids=[r['id'] for r in db.execute('SELECT id FROM content_items WHERE crawl_id=? AND page_id=?',(crawl_id,page_id)).fetchall()]
        if old_ids:
            db.execute('DELETE FROM content_search WHERE crawl_id=? AND content_id IN ('+','.join('?' for _ in old_ids)+')',(crawl_id,*old_ids))
        db.execute('INSERT OR REPLACE INTO extracted_pages(crawl_id,page_id,meta_json,extracted_at,method) VALUES(?,?,?,?,?)',(crawl_id,page_id,json.dumps(result['meta'],ensure_ascii=False),extracted_at,method))
        ids={}
        for item in result['items']:
            parent=ids.get(item['parent_index']) if item['parent_index'] is not None else None
            cur=db.execute('INSERT OR IGNORE INTO content_items(crawl_id,page_id,parent_content_id,content_type,heading,content_text,data_json,source_url,section_heading,dom_id,selector,source_anchor,original_link,extraction_method,extracted_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(crawl_id,page_id,parent,item['type'],item.get('heading'),item.get('text'),json.dumps(item.get('data'),ensure_ascii=False) if item.get('data') is not None else None,source_url,item.get('heading'),item.get('dom_id'),item.get('selector'),item.get('anchor'),item.get('original_link'),method,extracted_at,item['dedupe_key']))
            if cur.rowcount and cur.lastrowid:
                ids[item['index']]=cur.lastrowid
                if item.get('text'):
                    db.execute('INSERT INTO content_search(content_id,crawl_id,content_type,heading,body) VALUES(?,?,?,?,?)',(cur.lastrowid,crawl_id,item['type'],item.get('heading') or '',item['text']))
            else:
                row=db.execute('SELECT id FROM content_items WHERE crawl_id=? AND page_id=? AND dedupe_key=?',(crawl_id,page_id,item['dedupe_key'])).fetchone()
                if row:ids[item['index']]=row['id']
        db.execute('UPDATE pages SET extracted_at=? WHERE id=?',(extracted_at,page_id))
        db.execute('UPDATE crawls SET extracted_count=(SELECT COUNT(*) FROM content_items WHERE crawl_id=?),tables_discovered=(SELECT COUNT(*) FROM content_items WHERE crawl_id=? AND content_type="table"),interactive_discovered=(SELECT COUNT(*) FROM content_items WHERE crawl_id=? AND content_type IN ("accordion","tab","tab_panel")),embedded_discovered=(SELECT COUNT(*) FROM content_items WHERE crawl_id=? AND content_type="embedded_resource"),updated_at=? WHERE id=?',(crawl_id,crawl_id,crawl_id,crawl_id,extracted_at,crawl_id))
        store.activity(db,crawl_id,'section',f'Extracted {len(result["items"])} structured content items.',source_url)
    return len(result['items'])
