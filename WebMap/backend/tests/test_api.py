import tempfile
import unittest
from pathlib import Path
from backend.app.models.crawl import CrawlCreate
import backend.app.main as api
from backend.app.database.store import Store

class FakeScheduler:
    def __init__(self,store):self.store=store
    def start(self,crawl_id):
        with self.store.connect() as db:db.execute('UPDATE crawls SET status="running" WHERE id=?',(crawl_id,))
    def pause(self,crawl_id):
        with self.store.connect() as db:db.execute('UPDATE crawls SET status="paused" WHERE id=?',(crawl_id,))
    def resume(self,crawl_id):
        with self.store.connect() as db:db.execute('UPDATE crawls SET status="running" WHERE id=?',(crawl_id,))
    def cancel(self,crawl_id):
        with self.store.connect() as db:db.execute('UPDATE crawls SET status="cancelled" WHERE id=?',(crawl_id,))

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old_store=api.store;self.old_scheduler=api.scheduler;self.old_user_id=api._public_user_id
        api.store=Store(Path(self.tmp.name)/'api.sqlite3');api.scheduler=FakeScheduler(api.store)
        with api.store.connect() as db:
            db.execute("INSERT INTO users(email,password_hash,created_at) VALUES('public@webmap.local','disabled','test')")
            api._public_user_id=db.execute("SELECT id FROM users WHERE email='public@webmap.local'").fetchone()['id']
    def tearDown(self):
        api.store=self.old_store;api.scheduler=self.old_scheduler;api._public_user_id=self.old_user_id;self.tmp.cleanup()
    def test_crawl_lifecycle_and_resource_endpoints(self):
        crawl=api.create_crawl(CrawlCreate(url='https://example.org',maxDepth=2,maxPages=20))
        cid=crawl['id'];self.assertEqual(crawl['status'],'running')
        self.assertEqual(api.crawl_status(cid)['domain'],'example.org')
        self.assertEqual(api.pages(cid,limit=100,offset=0)['items'][0]['url'],'https://example.org/')
        self.assertEqual(api.documents(cid,limit=100,offset=0)['items'],[])
        self.assertEqual(api.pause(cid)['status'],'paused')
        self.assertEqual(api.resume(cid)['status'],'running')
        self.assertEqual(api.cancel(cid)['status'],'cancelled')
        self.assertEqual(api.health()['status'],'ok')

    def test_extraction_endpoints_return_structured_source_records(self):
        from backend.app.services.html_extractor import HtmlExtractor,persist_extraction
        crawl=api.create_crawl(CrawlCreate(url='https://example.org',maxDepth=1,maxPages=10));cid=crawl['id']
        page=api.store.pages(cid,limit=10)[0]
        source=b'<html><head><title>Portal</title></head><body><h1 id="heading">Programmes</h1><p>Financial support details.</p><table><caption>Amounts</caption><tr><th>Grant</th></tr><tr><td>500</td></tr></table><details><summary>Eligibility</summary><p>Open to applicants.</p></details></body></html>'
        with api.store.connect() as db:db.execute('UPDATE pages SET title="Portal",content_type="text/html" WHERE id=?',(page['id'],))
        extracted=HtmlExtractor().parse(source,'https://example.org/','Portal');persist_extraction(api.store,cid,page['id'],'https://example.org/',extracted)
        all_content=api.content(cid,limit=100,offset=0)['items']
        self.assertTrue(any(item['content_type']=='paragraph' and item['source_url']=='https://example.org/' for item in all_content))
        table=api.tables(cid,limit=100,offset=0)['items'][0];self.assertEqual(table['data']['caption'],'Amounts')
        self.assertTrue(any(item['content_type']=='accordion' for item in api.sections(cid,limit=100,offset=0)['items']))
        self.assertGreater(api.extraction_status(cid)['items_total'],0)
        self.assertTrue(api.search_content(cid,q='financial support',limit=10,offset=0)['items'])
    def test_unknown_crawl_is_404(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as err:api.crawl_status('missing')
        self.assertEqual(err.exception.status_code,404)

    def test_document_content_status_and_source_api(self):
        import io
        import fitz
        from types import SimpleNamespace
        from backend.app.services.document_processor import DocumentProcessor
        crawl=api.create_crawl(CrawlCreate(url='https://example.org',maxDepth=1,maxPages=10));cid=crawl['id']
        with api.store.connect() as db:
            cur=db.execute('INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at) VALUES(?,?,?,?,?,?)',(cid,'https://example.org/notice.pdf','notice.pdf','pdf','https://example.org/notices', '2026-01-01T00:00:00Z'));doc_id=cur.lastrowid
        pdf=fitz.open();pdf.new_page().insert_text((72,72),'Grant applications close 31 May');body=pdf.tobytes();pdf.close()
        class Headers:
            def get(self,key,default=None):return b'application/pdf' if key=='Content-Type' else default
        DocumentProcessor(api.store).download_and_process(doc_id,SimpleNamespace(body=body,status=200,headers=Headers()))
        self.assertEqual(api.document_detail(doc_id)['page_count'],1)
        items=api.document_content(doc_id,limit=20,offset=0)['items'];self.assertTrue(any('Grant applications' in (row['text'] or '') and row['source_url'].endswith('notice.pdf') for row in items))
        self.assertEqual(api.document_pages(doc_id,limit=20,offset=0)['items'][0]['page_number'],1)
        download=api.document_download(doc_id,inline=True)
        self.assertEqual(download.media_type,'application/pdf');self.assertIn('inline',download.headers.get('content-disposition',''))
        self.assertEqual(api.document_extraction_status(cid)['complete'],1)
        self.assertTrue(api.document_search(cid,q='applications close',limit=20,offset=0)['items'])
        self.assertEqual(api.recent_crawls(100)['items'][0]['id'],cid)

if __name__=='__main__':unittest.main()
