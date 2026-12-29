"""Bounded, deterministic extraction for publicly linked office documents."""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import fitz
import openpyxl
import pandas as pd
import pytesseract
import xlrd
from docx import Document
from pptx import Presentation
from backend.app.config import MAX_DOWNLOAD_BYTES, document_storage_path
from backend.app.database.store import Store, timestamp

ALLOWED = {'pdf','docx','xlsx','xls','csv','pptx','txt','html','htm'}
OFFICE_UNCOMPRESSED_LIMIT = 150 * 1024 * 1024
ROWS_LIMIT = 100_000

def _clean(value):
    if value is None: return ''
    if isinstance(value, datetime): return value.isoformat()
    return str(value).strip()

def _mime(extension):
    return {'pdf':'application/pdf','docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','xls':'application/vnd.ms-excel','pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation','csv':'text/csv','txt':'text/plain','html':'text/html','htm':'text/html'}.get(extension,'application/octet-stream')

class DocumentProcessor:
    def __init__(self, store, storage_path=None):
        self.store=store;self.storage_path=Path(storage_path or document_storage_path(store.path)).resolve()

    def download_and_process(self, document_id, response):
        with self.store.connect() as db:
            row=db.execute('SELECT d.*,c.options_json FROM documents d JOIN crawls c ON c.id=d.crawl_id WHERE d.id=?',(document_id,)).fetchone()
        if not row: return
        doc=dict(row); options=json.loads(doc['options_json']); limit=min(int(options.get('maxDocumentBytes',MAX_DOWNLOAD_BYTES)),MAX_DOWNLOAD_BYTES)
        body=response.body;ext=doc['file_type'].lower(); mime=response.headers.get('Content-Type',b'').decode('latin1').split(';')[0].strip().lower()
        if ext not in ALLOWED:
            self._status(document_id,'unsupported',mime=mime,error='This document format is recognized but not supported for extraction.')
            return
        try:
            if len(body)>limit: raise ValueError('Document exceeds configured maximum file size.')
            if response.status<200 or response.status>=300: raise ValueError('Document request returned HTTP %s.'%response.status)
            self._verify(ext,body,mime)
        except Exception as exc:
            self._error(document_id,'verify',str(exc));self._status(document_id,'failed',mime=mime,error=str(exc));raise
        digest=hashlib.sha256(body).hexdigest()
        with self.store.connect() as db:
            duplicate=db.execute('SELECT id,storage_path FROM documents WHERE crawl_id=? AND sha256=? AND id<>? LIMIT 1',(doc['crawl_id'],digest,document_id)).fetchone()
            if duplicate:
                db.execute('UPDATE documents SET sha256=NULL,storage_path=?,content_length=?,mime_type=?,downloaded_at=?,extraction_status="duplicate",duplicate_of_id=? WHERE id=?',(duplicate['storage_path'],len(body),mime,timestamp(),duplicate['id'],document_id));return
        self.storage_path.mkdir(parents=True,exist_ok=True)
        target=(self.storage_path / (digest+'.'+ext)).resolve()
        if self.storage_path not in target.parents: raise ValueError('Invalid managed storage path.')
        fd,tmp=tempfile.mkstemp(prefix='webmap-',dir=str(self.storage_path))
        try:
            with os.fdopen(fd,'wb') as stream: stream.write(body)
            os.replace(tmp,target)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        with self.store.connect() as db:
            db.execute('UPDATE documents SET sha256=?,storage_path=?,content_length=?,mime_type=?,downloaded_at=?,extraction_status="processing" WHERE id=?',(digest,str(target),len(body),mime,timestamp(),document_id))
        try: self._extract(document_id,target,doc,options)
        except Exception as exc:
            self._error(document_id,'extract',str(exc));self._status(document_id,'failed',error=str(exc))
            raise

    @staticmethod
    def _verify(ext, body, mime=''):
        expected={
            'pdf':{'application/pdf'},'docx':{'application/vnd.openxmlformats-officedocument.wordprocessingml.document'},
            'xlsx':{'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},'xls':{'application/vnd.ms-excel'},
            'pptx':{'application/vnd.openxmlformats-officedocument.presentationml.presentation'},'csv':{'text/csv','application/csv'},
            'txt':{'text/plain'},'html':{'text/html','application/xhtml+xml'},'htm':{'text/html','application/xhtml+xml'}
        }
        if mime and mime not in expected.get(ext,set()) and mime not in {'application/octet-stream','binary/octet-stream'}:
            raise ValueError('Response MIME type does not match the linked file extension.')
        if ext=='pdf' and not body.startswith(b'%PDF-'): raise ValueError('PDF signature check failed.')
        if ext=='xls' and not body.startswith(bytes.fromhex('D0CF11E0A1B11AE1')): raise ValueError('XLS signature check failed.')
        if ext in ('docx','xlsx','pptx'):
            if not body.startswith(b'PK') or len(body)>OFFICE_UNCOMPRESSED_LIMIT: raise ValueError('Office package signature or size check failed.')
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                total=0
                for info in archive.infolist():
                    if info.file_size>OFFICE_UNCOMPRESSED_LIMIT:
                        raise ValueError('Office package exceeds decompressed size limit.')
                    with archive.open(info) as member:
                        while True:
                            chunk=member.read(65536)
                            if not chunk:break
                            total+=len(chunk)
                            if total>OFFICE_UNCOMPRESSED_LIMIT:
                                raise ValueError('Office package exceeds decompressed size limit.')
                required={'docx':'word/document.xml','xlsx':'xl/workbook.xml','pptx':'ppt/presentation.xml'}[ext]
                if required not in archive.namelist(): raise ValueError('Office package is missing its document structure.')
        if ext in ('txt','csv','html','htm') and b'\x00' in body[:4096]: raise ValueError('Text file contains binary data.')

    def _insert_content(self, db, doc, kind, text, data=None, page=None, sheet=None, row=None, slide=None, heading=None, method='native'):
        value=_clean(text)
        if not value and data is None:return
        location=f'page:{page}' if page else f'sheet:{sheet}:row:{row}' if sheet else f'slide:{slide}' if slide else 'document'
        key=hashlib.sha256((kind+'|'+location+'|'+value+'|'+json.dumps(data,sort_keys=True,ensure_ascii=False,default=str)).encode()).hexdigest()
        cur=db.execute('INSERT OR IGNORE INTO document_content(document_id,content_type,text,data_json,page_number,sheet_name,row_number,slide_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(doc['id'],kind,value,json.dumps(data,ensure_ascii=False,default=str) if data is not None else None,page,sheet,row,slide,heading,doc['url'],method,timestamp(),key))
        if cur.rowcount:
            content_id=cur.lastrowid
            db.execute('INSERT INTO document_search(document_id,content_id,crawl_id,content_type,location,title,body) VALUES(?,?,?,?,?,?,?)',(doc['id'],content_id,doc['crawl_id'],kind,location,doc['filename'],value or json.dumps(data,ensure_ascii=False,default=str)))

    def _extract(self, document_id, path, doc, options):
        ext=doc['file_type'].lower();meta={'filename':doc['filename']};method='native'
        with self.store.connect() as db:
            if ext=='pdf': meta=self._pdf(db,doc,path,options);method='pymupdf'
            elif ext=='docx': meta=self._docx(db,doc,path);method='python-docx'
            elif ext in ('xlsx','xls'): meta=self._spreadsheet(db,doc,path,ext);method='openpyxl' if ext=='xlsx' else 'xlrd'
            elif ext=='csv': meta=self._csv(db,doc,path);method='pandas/csv'
            elif ext=='pptx': meta=self._pptx(db,doc,path);method='python-pptx'
            elif ext in ('txt','html','htm'):
                raw=path.read_bytes(); text=raw.decode('utf-8-sig',errors='replace')
                if ext in ('html','htm'):
                    from bs4 import BeautifulSoup
                    soup=BeautifulSoup(text,'html.parser');title=soup.title.get_text(' ',strip=True) if soup.title else doc['filename'];heading=''
                    for node in soup.select('h1,h2,h3,h4,h5,h6,p,li,blockquote'):
                        value=node.get_text(' ',strip=True)
                        if node.name.startswith('h'):heading=value;kind='heading'
                        elif node.name=='li':kind='list_item'
                        elif node.name=='blockquote':kind='blockquote'
                        else:kind='paragraph'
                        self._insert_content(db,doc,kind,value,heading=heading)
                    for index,table in enumerate(soup.find_all('table'),1):
                        rows=[[cell.get_text(' ',strip=True) for cell in row.find_all(['th','td'],recursive=False)] for row in table.find_all('tr')]
                        payload={'headers':rows[0] if rows else [],'rows':rows[1:] if rows else [],'cells':rows}
                        db.execute('INSERT INTO document_tables(document_id,caption,table_json) VALUES(?,?,?)',(doc['id'],table.find('caption').get_text(' ',strip=True) if table.find('caption') else 'Table %d'%index,json.dumps(payload,ensure_ascii=False)))
                        self._insert_content(db,doc,'table',json.dumps(payload,ensure_ascii=False),payload)
                    for anchor in soup.find_all('a',href=True):self._insert_content(db,doc,'hyperlink',anchor.get_text(' ',strip=True) or anchor['href'],{'uri':anchor['href']})
                    meta={'title':title}
                else:
                    self._insert_content(db,doc,'paragraph',text);meta={'title':doc['filename']}
            db.execute('INSERT OR REPLACE INTO document_metadata(document_id,title,author,creation_date,page_count,sheet_count,slide_count,metadata_json,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(document_id,meta.get('title') or doc['filename'],meta.get('author'),meta.get('creation_date'),meta.get('page_count'),meta.get('sheet_count'),meta.get('slide_count'),json.dumps(meta,ensure_ascii=False,default=str),timestamp()))
            db.execute('UPDATE documents SET extraction_status="complete",extraction_method=?,error_message=NULL WHERE id=?',(method,document_id))
            self.store.activity(db,doc['crawl_id'],'document',f'Document processed: {doc["filename"]}',doc['url'])

    def _pdf(self,db,doc,path,options):
        pdf=fitz.open(path); metadata=dict(pdf.metadata or {});has_ocr=False;page_count=len(pdf)
        languages=options.get('ocrLanguages','eng')
        if not re.fullmatch(r'[a-z]{3}(\+[a-z]{3})*',languages):languages='eng'
        for i,page in enumerate(pdf,1):
            text=page.get_text('text').strip(); mode='pymupdf';confidence=None
            if page.get_images() and options.get('ocrEnabled',False) and (not text or len(text)<100):
                try:
                    pix=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False); image=__import__('PIL.Image',fromlist=['Image']).open(io.BytesIO(pix.tobytes('png')))
                    data=pytesseract.image_to_data(image,lang=languages,output_type=pytesseract.Output.DICT,timeout=20)
                    words=[];scores=[]
                    for word,score in zip(data.get('text',[]),data.get('conf',[])):
                        if word.strip(): words.append(word); scores.extend([float(score)] if float(score)>=0 else [])
                    ocr_text=' '.join(words);text='\n'.join(part for part in (text,ocr_text) if part);confidence=sum(scores)/len(scores) if scores else None;mode='pymupdf+tesseract' if len(text)>len(ocr_text) else 'tesseract';has_ocr=True
                    db.execute('INSERT OR REPLACE INTO ocr_results(document_id,page_number,text,language,confidence,created_at) VALUES(?,?,?,?,?,?)',(doc['id'],i,ocr_text,languages,confidence,timestamp()))
                except Exception as exc:self._error(doc['id'],'ocr-page-%s'%i,str(exc))
            db.execute('INSERT OR REPLACE INTO document_pages(document_id,page_number,text,extraction_method,ocr_confidence) VALUES(?,?,?,?,?)',(doc['id'],i,text,mode,confidence))
            if text:
                blocks=[]
                for block in page.get_text('dict').get('blocks',[]):
                    if block.get('type')!=0:continue
                    spans=[span for line in block.get('lines',[]) for span in line.get('spans',[]) if span.get('text','').strip()]
                    block_text=' '.join(span['text'].strip() for span in spans).strip()
                    if block_text:blocks.append((block_text,max([span.get('size',0) for span in spans] or [0])))
                sizes=[size for _,size in blocks if size>0];average=sum(sizes)/len(sizes) if sizes else 0
                if blocks:
                    for block_text,size in blocks:
                        kind='heading' if average and size>=average*1.2 and len(block_text)<200 else 'paragraph'
                        self._insert_content(db,doc,kind,block_text,page=i,heading=block_text if kind=='heading' else None,method=mode)
                else:self._insert_content(db,doc,'paragraph',text,page=i,method=mode)
            for link in page.get_links():
                uri=link.get('uri')
                if uri:self._insert_content(db,doc,'hyperlink',uri,page=i,data={'uri':uri,'rect':list(link.get('from',[]))})
            try:
                tables=page.find_tables().tables
                for ix,table in enumerate(tables,1):
                    rows=table.extract();payload={'headers':rows[0] if rows else [],'rows':rows[1:] if rows else [],'cells':rows}
                    db.execute('INSERT INTO document_tables(document_id,caption,table_json,page_number) VALUES(?,?,?,?)',(doc['id'],'Table %d'%ix,json.dumps(payload,ensure_ascii=False),i))
                    self._insert_content(db,doc,'table',json.dumps(payload,ensure_ascii=False),payload,page=i,heading='Table %d'%ix)
            except Exception as exc:self._error(doc['id'],'table-page-%s'%i,str(exc))
        pdf.close();return {'title':metadata.get('title'),'author':metadata.get('author'),'creation_date':metadata.get('creationDate'),'page_count':page_count,'ocr_enabled':bool(options.get('ocrEnabled')),'ocr_languages':languages,'ocr_pages':db.execute('SELECT COUNT(*) FROM ocr_results WHERE document_id=?',(doc['id'],)).fetchone()[0],'ocr_status':'processed' if has_ocr else 'not-needed-or-disabled'}

    def _docx(self,db,doc,path):
        obj=Document(path);metadata=obj.core_properties;heading=''
        for p in obj.paragraphs:
            if p.style and p.style.name.lower().startswith('heading'):heading=p.text
            kind='heading' if p.style and p.style.name.lower().startswith('heading') else 'list_item' if p._p.pPr is not None and p._p.pPr.numPr is not None else 'paragraph'
            self._insert_content(db,doc,kind,p.text,heading=heading)
        for rel in obj.part.rels.values():
            if rel.reltype.endswith('/hyperlink'):self._insert_content(db,doc,'hyperlink',rel.target_ref,data={'uri':rel.target_ref})
        for i,table in enumerate(obj.tables,1):
            rows=[[cell.text for cell in row.cells] for row in table.rows];payload={'headers':rows[0] if rows else [],'rows':rows[1:] if rows else [],'cells':rows}
            db.execute('INSERT INTO document_tables(document_id,caption,table_json) VALUES(?,?,?)',(doc['id'],'Table %d'%i,json.dumps(payload,ensure_ascii=False)))
            self._insert_content(db,doc,'table',json.dumps(payload,ensure_ascii=False),payload,heading='Table %d'%i)
        for section in obj.sections:
            for label,container in (('header',section.header),('footer',section.footer)):
                for p in container.paragraphs:
                    if p.text.strip():self._insert_content(db,doc,label,p.text)
        return {'title':metadata.title,'author':metadata.author,'creation_date':metadata.created.isoformat() if metadata.created else None}

    def _spreadsheet(self,db,doc,path,ext):
        if ext=='xlsx':
            book=openpyxl.load_workbook(path,data_only=False,read_only=False,keep_links=False);sheets=book.worksheets;names=book.sheetnames
            values=lambda sh: sh.iter_rows(values_only=False)
            hidden=lambda sh: sh.sheet_state!='visible'
            dimensions=lambda sh:(sh.max_row,sh.max_column)
            merged=lambda sh:[str(r) for r in sh.merged_cells.ranges]
            cellvalue=lambda cell:cell.value
            hyperlink=lambda cell:cell.hyperlink.target if cell.hyperlink else None
        else:
            book=xlrd.open_workbook(path);names=book.sheet_names();sheets=[book.sheet_by_name(n) for n in names]
            values=lambda sh: ([sh.cell(r,c) for c in range(sh.ncols)] for r in range(sh.nrows))
            hidden=lambda sh:False;dimensions=lambda sh:(sh.nrows,sh.ncols);merged=lambda sh:[]
            cellvalue=lambda cell:cell.value;hyperlink=lambda cell:None
        db.execute('INSERT OR REPLACE INTO spreadsheet_workbooks(document_id,workbook_name,sheet_count,metadata_json) VALUES(?,?,?,?)',(doc['id'],doc['filename'],len(sheets),'{}'))
        for pos,sh in enumerate(sheets,1):
            name=names[pos-1];maxrow,maxcol=dimensions(sh)
            headers=[]
            cur=db.execute('INSERT OR IGNORE INTO spreadsheet_sheets(document_id,sheet_name,position,max_row,max_column,hidden,merged_cells_json) VALUES(?,?,?,?,?,?,?)',(doc['id'],name,pos,maxrow,maxcol,int(hidden(sh)),json.dumps(merged(sh))))
            sheet_id=db.execute('SELECT id FROM spreadsheet_sheets WHERE document_id=? AND sheet_name=?',(doc['id'],name)).fetchone()[0]
            for ridx,row in enumerate(values(sh),1):
                if ridx>ROWS_LIMIT:break
                cells=[]
                for cell in row:
                    val=cellvalue(cell);link=hyperlink(cell) if ext=='xlsx' else None
                    if ext=='xls' and cell.ctype==xlrd.XL_CELL_ERROR: val=''
                    cells.append({'value':_clean(val),'formula':_clean(val) if isinstance(val,str) and val.startswith('=') else None,'hyperlink':link})
                if ridx==1:headers=[cell['value'] for cell in cells]
                rowtext=' | '.join(cell['value'] for cell in cells if cell['value'])
                db.execute('INSERT OR IGNORE INTO spreadsheet_rows(document_id,sheet_id,row_number,row_json,text) VALUES(?,?,?,?,?)',(doc['id'],sheet_id,ridx,json.dumps(cells,ensure_ascii=False),rowtext))
                self._insert_content(db,doc,'spreadsheet_row',rowtext,cells,sheet=name,row=ridx,heading='Row %d'%ridx)
                if any(cell['hyperlink'] for cell in cells):
                    for cell in cells:
                        if cell['hyperlink']:self._insert_content(db,doc,'hyperlink',cell['hyperlink'],{'uri':cell['hyperlink']},sheet=name,row=ridx)
            db.execute('INSERT INTO document_tables(document_id,caption,table_json,sheet_name) VALUES(?,?,?,?)',(doc['id'],name,json.dumps({'rows_extracted':min(maxrow,ROWS_LIMIT),'columns':maxcol,'headers':headers,'merged_cells':merged(sh)},ensure_ascii=False),name))
        return {'title':doc['filename'],'sheet_count':len(sheets)}

    def _csv(self,db,doc,path):
        raw=path.read_bytes();text=None;encoding='utf-8-sig'
        for candidate in ('utf-8-sig','utf-8','cp1252','latin1'):
            try:text=raw.decode(candidate);encoding=candidate;break
            except UnicodeDecodeError:continue
        sample=text[:8192]
        try:dialect=csv.Sniffer().sniff(sample,delimiters=',;\t|')
        except csv.Error:dialect=csv.excel
        try:
            frame=pd.read_csv(io.StringIO(text),sep=dialect.delimiter,dtype=str,keep_default_na=False,on_bad_lines='skip',engine='python')
            rows=[list(frame.columns)]+frame.values.tolist()
        except Exception:rows=list(csv.reader(io.StringIO(text),dialect))
        db.execute('INSERT OR REPLACE INTO spreadsheet_workbooks(document_id,workbook_name,sheet_count,metadata_json) VALUES(?,?,1,?)',(doc['id'],doc['filename'],json.dumps({'encoding':encoding,'delimiter':dialect.delimiter})))
        cur=db.execute('INSERT OR IGNORE INTO spreadsheet_sheets(document_id,sheet_name,position,max_row,max_column) VALUES(?,?,?,?,?)',(doc['id'],'CSV',1,len(rows),max((len(r) for r in rows),default=0)));sheet_id=db.execute('SELECT id FROM spreadsheet_sheets WHERE document_id=? AND sheet_name="CSV"',(doc['id'],)).fetchone()[0]
        for i,row in enumerate(rows[:ROWS_LIMIT],1):
            cells=[{'value':c,'formula':None,'hyperlink':None} for c in row];line=' | '.join(row)
            db.execute('INSERT OR IGNORE INTO spreadsheet_rows(document_id,sheet_id,row_number,row_json,text) VALUES(?,?,?,?,?)',(doc['id'],sheet_id,i,json.dumps(cells,ensure_ascii=False),line))
            self._insert_content(db,doc,'spreadsheet_row',line,cells,sheet='CSV',row=i)
        db.execute('INSERT INTO document_tables(document_id,caption,table_json,sheet_name) VALUES(?,?,?,?)',(doc['id'],'CSV records',json.dumps({'headers':rows[0] if rows else [],'row_count':len(rows)-1}), 'CSV'))
        return {'title':doc['filename'],'sheet_count':1,'encoding':encoding,'delimiter':dialect.delimiter}

    def _pptx(self,db,doc,path):
        deck=Presentation(path);props=deck.core_properties
        for number,slide in enumerate(deck.slides,1):
            texts=[]
            for shape in slide.shapes:
                if getattr(shape,'has_text_frame',False):
                    text=shape.text.strip()
                    if text:
                        texts.append(text);self._insert_content(db,doc,'slide_text',text,slide=number,heading='Slide %d'%number)
                if getattr(shape,'has_table',False):
                    rows=[[cell.text for cell in row.cells] for row in shape.table.rows];payload={'headers':rows[0] if rows else [],'rows':rows[1:] if rows else [],'cells':rows}
                    db.execute('INSERT INTO document_tables(document_id,caption,table_json,slide_number) VALUES(?,?,?,?)',(doc['id'],'Slide %d table'%number,json.dumps(payload,ensure_ascii=False),number))
                    self._insert_content(db,doc,'table',json.dumps(payload,ensure_ascii=False),payload,slide=number)
            try:
                notes=slide.notes_slide.notes_text_frame.text.strip()
                if notes:self._insert_content(db,doc,'speaker_notes',notes,slide=number)
            except Exception:pass
        return {'title':props.title or Path(doc['filename']).stem,'author':props.author,'creation_date':props.created.isoformat() if props.created else None,'slide_count':len(deck.slides)}

    def _status(self,doc_id,status,mime=None,error=None):
        with self.store.connect() as db:db.execute('UPDATE documents SET extraction_status=?,mime_type=COALESCE(?,mime_type),error_message=? WHERE id=?',(status,mime,error,doc_id))
    def _error(self,doc_id,stage,message):
        with self.store.connect() as db:db.execute('INSERT INTO document_processing_errors(document_id,stage,message,created_at) VALUES(?,?,?,?)',(doc_id,stage,message,timestamp()))
