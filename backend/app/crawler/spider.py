import ipaddress
import os
import socket
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
import scrapy
from scrapy import signals
from scrapy.http import Response, TextResponse
from backend.app.config import USER_AGENT
from backend.app.crawler.deduplication import Deduplicator
from backend.app.crawler.url_normalizer import normalize_url, is_internal
from backend.app.database.store import Store, timestamp
from backend.app.crawler.robots import RobotsPolicy
from backend.app.services.html_extractor import HtmlExtractor,persist_extraction
from backend.app.services.dynamic_extract import needs_browser,render_page

DOC_TYPES={'pdf','docx','doc','xlsx','xls','csv','pptx','ppt','txt','docm','xlsm','pptm'}
PROCESSABLE_DOC_TYPES={'pdf','docx','xlsx','xls','csv','pptx','txt'}
ASSET_TYPES={'jpg','jpeg','png','gif','svg','webp','ico','bmp','tif','tiff','avif','css','js','map','woff','woff2','ttf','eot','otf','mp3','mp4','webm','avi','mov','wav','ogg','zip','rar','gz','tar','7z','exe','dmg','apk'}

class PublicHostMiddleware:
    """Block private/reserved destinations before requests to reduce SSRF exposure."""
    def process_request(self, request, spider):
        host=urlsplit(request.url).hostname
        if not host:return None
        if os.environ.get('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS') == '1':return None
        try:addrs={item[4][0] for item in socket.getaddrinfo(host,None)}
        except OSError:raise scrapy.exceptions.IgnoreRequest(f'Could not resolve host: {host}')
        for value in addrs:
            address=ipaddress.ip_address(value)
            if not address.is_global:raise scrapy.exceptions.IgnoreRequest(f'Blocked non-public destination: {host}')
        return None
    def process_response(self,request,response,spider):
        if 300<=response.status<400:
            location=response.headers.get('Location',b'').decode('latin1')
            target=normalize_url(location,response.url)
            source=normalize_url(request.url)
            if target and source:
                with spider.store.connect() as db:
                    db.execute('UPDATE pages SET status_code=?,redirect_url=?,state="redirected" WHERE crawl_id=? AND url=?',(response.status,target,spider.crawl_id,source))
                    spider.store.activity(db,spider.crawl_id,'link',f'Redirect ({response.status}) to {target}',source)
        return response

class WebMapSpider(scrapy.Spider):
    name='webmap'
    custom_settings={'ROBOTSTXT_OBEY':True,'AUTOTHROTTLE_ENABLED':True,'LOG_LEVEL':'WARNING'}
    @classmethod
    def from_crawler(cls,crawler,*args,**kwargs):
        spider=super().from_crawler(crawler,*args,**kwargs)
        crawler.signals.connect(spider.on_response_received,signal=signals.response_received)
        return spider
    def __init__(self,crawl_id,store_path,**kwargs):
        super().__init__(**kwargs);self.crawl_id=crawl_id;self.store=Store(store_path)
        self.dedup=Deduplicator(self.store);self.crawl=self.store.get_crawl(crawl_id)
        self.options=self.crawl['options'];self.domain=self.crawl['domain'];self.include_subdomains=self.options.get('includeSubdomains',False)
        self.allow_external=bool(self.options.get('allowExternal',False))
        self.only_domain=self.options.get('sameDomainOnly',True) and not self.allow_external
        self.max_depth=int(self.options.get('maxDepth',3));self.max_pages=int(self.options.get('maxPages',100))
        self.include_documents=bool(self.options.get('includeDocuments',True));self.seen=set();self.sitemap_seen=set()
    def _initial_requests(self):
        self.set_status('running','crawling')
        start=self.crawl['start_url']
        with self.store.connect() as db: queued=db.execute('SELECT url,parent_url,depth FROM pages WHERE crawl_id=? AND state="queued" ORDER BY id',(self.crawl_id,)).fetchall()
        for page in queued:
            yield scrapy.Request(page['url'],callback=self.parse_page,errback=self.errback,meta={'depth':page['depth'],'parent':page['parent_url']},dont_filter=True)
        robots=RobotsPolicy.robots_url(start)
        yield scrapy.Request(robots,callback=self.parse_robots,errback=self.errback,meta={'resource_type':'robots'},dont_filter=True)
    def start_requests(self):
        # Compatibility for Scrapy releases before 2.13.
        yield from self._initial_requests()
    async def start(self):
        # Scrapy 2.13+ uses the async start hook. Keep this explicit so queued
        # pages are never mistaken for a successfully completed empty crawl.
        for request in self._initial_requests():
            yield request
    def set_status(self,status,stage=None):
        with self.store.connect() as db:
            db.execute('UPDATE crawls SET status=?,stage=COALESCE(?,stage),updated_at=? WHERE id=?',(status,stage,timestamp(),self.crawl_id))
    def on_response_received(self,response,request,spider):
        # Redirect updates and activity logs are recorded in PublicHostMiddleware.process_response.
        return None
    def parse_robots(self,response):
        if response.status<400:
            for sitemap in RobotsPolicy.sitemap_urls(response.text,response.url):yield self.sitemap_request(sitemap)
        else:self.log('robots.txt unavailable; Scrapy robots middleware remains enabled')
    def sitemap_request(self,url):
        normalized=normalize_url(url)
        if not normalized or normalized in self.sitemap_seen:return None
        self.sitemap_seen.add(normalized)
        return scrapy.Request(normalized,callback=self.parse_sitemap,errback=self.errback,meta={'resource_type':'sitemap'},dont_filter=True)
    def parse_sitemap(self,response):
        try:root=ET.fromstring(response.body)
        except ET.ParseError:return
        kind=root.tag.rsplit('}',1)[-1].lower()
        for loc in root.findall('.//{*}loc'):
            target=normalize_url(loc.text or '',response.url)
            if not target:continue
            if kind=='sitemapindex':
                request=self.sitemap_request(target)
                if request:yield request
            else:
                internal=is_internal(target,self.domain,self.include_subdomains)
                if internal or self.allow_external:
                    if self.can_queue(target,response.url,0,internal):
                        yield scrapy.Request(target,callback=self.parse_page,errback=self.errback,meta={'depth':0,'parent':response.url})
    def parse_page(self,response):
        if not isinstance(response,TextResponse):
            skipped=normalize_url(response.request.url)
            if skipped:
                with self.store.connect() as db:
                    db.execute('UPDATE pages SET status_code=?,content_type=?,state="visited" WHERE crawl_id=? AND url=?',(response.status,response.headers.get('Content-Type',b'').decode('latin1').split(';')[0] or None,self.crawl_id,skipped))
            return
        redirect_chain=response.meta.get('redirect_urls',[])
        if redirect_chain:
            redirect_source=normalize_url(redirect_chain[0])
            redirect_target=normalize_url(response.url)
            if redirect_source and redirect_target:
                with self.store.connect() as db:
                    db.execute('UPDATE pages SET status_code=?,redirect_url=?,state="visited" WHERE crawl_id=? AND url=?',(response.status,redirect_target,self.crawl_id,redirect_source))
                    self.store.activity(db,self.crawl_id,'link',f'Redirected to {redirect_target}',redirect_source)
        url=normalize_url(response.request.url)
        if not url or url in self.seen:return
        self.seen.add(url)
        depth=int(response.meta.get('depth',0));parent=response.meta.get('parent')
        canonical=response.css('link[rel~="canonical"]::attr(href)').get()
        canonical=normalize_url(canonical,response.url) if canonical else None
        title=' '.join(response.css('title::text').getall()).strip() or None
        language=response.css('html::attr(lang)').get()
        content_type=response.headers.get('Content-Type',b'').decode('latin1').split(';')[0] or None
        with self.store.connect() as db:
            redirect_url=normalize_url(response.url) if normalize_url(response.url)!=url else None
            db.execute('UPDATE pages SET title=?,status_code=?,content_type=?,parent_url=?,depth=?,canonical_url=?,redirect_url=?,language=?,state=? WHERE crawl_id=? AND url=?',(title,response.status,content_type,parent,depth,canonical,redirect_url,language,'visited',self.crawl_id,url))
            self.store.activity(db,self.crawl_id,'page',f'Page discovered (HTTP {response.status}).',url)
            if redirect_url:self.store.activity(db,self.crawl_id,'link',f'Redirected to {redirect_url}',url)
            db.execute('UPDATE crawls SET pages_discovered=(SELECT COUNT(*) FROM pages WHERE crawl_id=? AND state="visited"),updated_at=? WHERE id=?',(self.crawl_id,timestamp(),self.crawl_id))
            page_row=db.execute('SELECT id FROM pages WHERE crawl_id=? AND url=?',(self.crawl_id,url)).fetchone()
        if response.status>=400:
            self.record_error(url,f'HTTP {response.status}',response.status);return
        if content_type and 'html' in content_type.lower() and page_row and len(response.body)<=int(self.options.get('maxPageBytes',2*1024*1024)):
            try:
                source_body=response.body;method='static_html'
                if needs_browser(response.body,bool(self.options.get('inspectJavaScript',True))):
                    try:
                        rendered=render_page(url,timeout=int(self.options.get('maxPageLoadTime',12))+8)
                        source_body=rendered['html'].encode('utf-8');method='playwright'
                    except Exception as dynamic_error:
                        self.record_error(url,f'Dynamic rendering unavailable; static HTML retained: {dynamic_error}')
                extracted=HtmlExtractor().parse(source_body,url,title)
                persist_extraction(self.store,self.crawl_id,page_row['id'],url,extracted,method)
            except Exception as exc:
                self.record_error(url,f'HTML extraction failed: {exc}')
        if depth>=self.max_depth or len(self.seen)>=self.max_pages:return
        for href in response.css('a::attr(href)').getall():
            target=normalize_url(href,response.url)
            if not target:continue
            extension=Path(unquote(urlsplit(target).path)).suffix.lower().lstrip('.')
            if self.include_documents and extension in DOC_TYPES:
                document_id=self.save_document(target,url,extension)
                if document_id and extension in PROCESSABLE_DOC_TYPES:
                    limit=int(self.options.get('maxDocumentBytes',25_000_000))
                    yield scrapy.Request(target,callback=self.download_document,errback=self.errback,meta={'resource_type':'document','document_id':document_id,'download_maxsize':limit,'max_retry_times':2},priority=-1)
                continue
            if extension in ASSET_TYPES:continue
            internal=is_internal(target,self.domain,self.include_subdomains)
            if self.only_domain and not internal:continue
            if not internal and not self.allow_external:continue
            if target in self.seen:continue
            if self.can_queue(target,url,depth+1,internal):
                yield scrapy.Request(target,callback=self.parse_page,errback=self.errback,meta={'depth':depth+1,'parent':url})
    def can_queue(self,target,parent,depth,internal):
        with self.store.connect() as db:
            count=db.execute('SELECT COUNT(*) FROM pages WHERE crawl_id=?',(self.crawl_id,)).fetchone()[0]
        if count>=self.max_pages:return False
        self.dedup.enqueue_page(self.crawl_id,target,parent,depth,internal)
        return True
    def save_document(self,url,source,extension):
        filename=unquote(Path(urlsplit(url).path).name) or f'download.{extension}'
        with self.store.connect() as db:
            cur=db.execute('INSERT OR IGNORE INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at) VALUES(?,?,?,?,?,?)',(self.crawl_id,url,filename,extension,source,timestamp()))
            if cur.rowcount:
                supported=extension in PROCESSABLE_DOC_TYPES
                if not supported:db.execute('UPDATE documents SET extraction_status="unsupported",error_message=? WHERE id=?',('This document format is recognized but not supported for extraction.',cur.lastrowid))
                self.store.activity(db,self.crawl_id,'document',f'{extension.upper()} document discovered: {filename}',url)
                db.execute('UPDATE crawls SET documents_discovered=documents_discovered+1,updated_at=? WHERE id=?',(timestamp(),self.crawl_id))
                return cur.lastrowid
            existing=db.execute('SELECT id,extraction_status FROM documents WHERE crawl_id=? AND url=?',(self.crawl_id,url)).fetchone()
            if existing and existing['extraction_status'] in ('discovered','failed'):return existing['id']
        return None
    def download_document(self,response):
        from backend.app.services.document_processor import DocumentProcessor
        document_id=response.meta['document_id']
        try:
            from backend.app.config import document_storage_path
            DocumentProcessor(self.store,document_storage_path(self.store.path)).download_and_process(document_id,response)
        except Exception as exc:
            with self.store.connect() as db:
                db.execute('UPDATE documents SET extraction_status="failed",error_message=? WHERE id=?',(str(exc),document_id))
                db.execute('INSERT INTO document_processing_errors(document_id,stage,message,created_at) VALUES(?,?,?,?)',(document_id,'download-or-extraction',str(exc),timestamp()))
            self.record_error(response.url,f'Document processing failed: {exc}',response.status)
    def errback(self,failure):
        request=failure.request
        response=getattr(failure.value,'response',None)
        status=getattr(response,'status',None)
        if request.meta.get('resource_type')=='robots' and status==404:
            self.log('robots.txt returned 404; continuing crawl.')
            return
        message=f'HTTP {status}' if status else str(failure.value)
        if request.meta.get('document_id'):
            with self.store.connect() as db:
                db.execute('UPDATE documents SET extraction_status="failed",error_message=? WHERE id=?',(message,request.meta['document_id']))
                db.execute('INSERT INTO document_processing_errors(document_id,stage,message,created_at) VALUES(?,?,?,?)',(request.meta['document_id'],'download',message,timestamp()))
        elif request.meta.get('resource_type') not in ('robots','sitemap'):
            normalized=normalize_url(request.url)
            if normalized:
                lower=message.lower()
                page_state='blocked' if ('robots.txt' in lower or 'non-public' in lower) else 'error'
                with self.store.connect() as db:
                    db.execute('UPDATE pages SET state=?,status_code=COALESCE(?,status_code) WHERE crawl_id=? AND url=? AND state="queued"',(page_state,status,self.crawl_id,normalized))
        self.record_error(request.url,message,status)
    def record_error(self,url,message,status=None):
        with self.store.connect() as db:
            db.execute('INSERT INTO crawl_errors(crawl_id,url,message,status_code,created_at) VALUES(?,?,?,?,?)',(self.crawl_id,url,message,status,timestamp()))
            self.store.activity(db,self.crawl_id,'error',message,url)
            db.execute('UPDATE crawls SET errors_count=errors_count+1,last_error=?,updated_at=? WHERE id=?',(message,timestamp(),self.crawl_id))
    def closed(self,reason):
        crawl=self.store.get_crawl(self.crawl_id)
        if crawl and crawl['status'] not in ('cancelled','paused'):
            with self.store.connect() as db:
                remaining=db.execute('SELECT COUNT(*) FROM pages WHERE crawl_id=? AND state="queued"',(self.crawl_id,)).fetchone()[0]
                successful=reason=='finished' and remaining==0
                message=(f'Crawl completed: {self.crawl_id} finished with all queued pages processed.' if successful else
                         f'Crawl did not finish cleanly ({reason}); {remaining} page(s) remain queued.' if remaining else
                         f'Crawl stopped: {reason}.')
                db.execute('UPDATE crawls SET status=?,stage=?,last_error=?,updated_at=?,finished_at=?,worker_pid=NULL WHERE id=?',('complete' if successful else 'failed','complete' if successful else 'error',None if successful else message,timestamp(),timestamp(),self.crawl_id))
                self.store.activity(db,self.crawl_id,'info' if successful else 'error',message)
