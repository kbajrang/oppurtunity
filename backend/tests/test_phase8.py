import tempfile
import unittest
from pathlib import Path
from starlette.requests import Request
import backend.app.main as api
from backend.app.database.store import Store
from backend.app.models.crawl import CrawlCreate

class FakeScheduler:
    def __init__(self,store):self.store=store
    def start(self,crawl_id):
        with self.store.connect() as db:db.execute('UPDATE crawls SET status="running" WHERE id=?',(crawl_id,))
    def pause(self,crawl_id):pass
    def resume(self,crawl_id):pass
    def cancel(self,crawl_id):pass


class PhaseEightTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old_store=api.store;self.old_scheduler=api.scheduler;self.old_user_id=api._public_user_id
        api.store=Store(Path(self.tmp.name)/'phase8.sqlite3');api.scheduler=FakeScheduler(api.store)
        with api.store.connect() as db:
            db.execute("INSERT INTO users(email,password_hash,created_at) VALUES('public@webmap.local','disabled','test')")
            api._public_user_id=db.execute("SELECT id FROM users WHERE email='public@webmap.local'").fetchone()['id']

    def tearDown(self):
        api.store=self.old_store;api.scheduler=self.old_scheduler;api._public_user_id=self.old_user_id;self.tmp.cleanup()

    def request(self,user_id=None):
        scope={'type':'http','method':'GET','path':'/api','headers':[],'client':('127.0.0.1',10000),'server':('localhost',8000),'scheme':'http','query_string':b''}
        return Request(scope)

    def test_public_shared_projects_search_and_crawls(self):
        request=self.request()
        project=api.create_research_project({'name':'Water research'},request)
        crawl=api.create_project_website(project['id'],CrawlCreate(url='https://example.org',maxDepth=1,maxPages=5),request)
        self.assertTrue(api._owned_crawl(crawl['id'],api._public_user_id))
        self.assertEqual(api.project_websites(project['id'],request)['items'][0]['domain'],'example.org')
        from backend.app.services.html_extractor import HtmlExtractor,persist_extraction
        page=api.store.pages(crawl['id'],limit=10)[0]
        extracted=HtmlExtractor().parse(b'<html><title>Water Grants</title><body><h1>Water grants</h1><p>Applications include community water conservation support.</p></body></html>','https://example.org/','Water Grants')
        persist_extraction(api.store,crawl['id'],page['id'],'https://example.org/',extracted)
        matches=api.research_search(request,crawl_ids=crawl['id'],q='community water',limit=20,offset=0)['items']
        self.assertTrue(matches);self.assertIn('community water',matches[0]['text'].lower());self.assertEqual(matches[0]['source_url'],'https://example.org/')
        self.assertEqual(api.project_websites(project['id'],self.request(999999))['items'][0]['domain'],'example.org')

    def test_report_export_and_project_csv(self):
        request=self.request()
        project=api.create_research_project({'name':'Biodiversity'},request)
        self.assertEqual(api.export_project_report(project['id'],request,'pdf').media_type,'application/pdf')
        self.assertEqual(api.export_project_report(project['id'],request,'docx').media_type,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        self.assertEqual(api.export_project_csv(project['id'],request).media_type,'text/csv')
        self.assertEqual(api._csv_cell('=CMD()'),"'=CMD()")
        self.assertEqual(api._csv_cell('Normal grant'),'Normal grant')

    def test_research_endpoints_and_document_file_type_filter(self):
        request=self.request()
        project=api.create_research_project({'name':'CSR & Funding'},request)
        crawl=api.create_crawl(CrawlCreate(url='https://example.org',maxDepth=1,maxPages=5),request)
        added=api.add_existing_website(project['id'],crawl['id'],request)
        self.assertTrue(added['added'])
        self.assertEqual(api.research_opportunities(request,crawl_ids=crawl['id'],limit=100,offset=0)['total'],0)
        self.assertEqual(api.research_organisations(request,crawl_ids=crawl['id'])['total'],0)
        self.assertEqual(api.combined_research_graph(request,crawl_ids=crawl['id'],limit=250)['website_count'],1)
        with api.store.connect() as db:
            d1=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",(crawl['id'],'https://example.org/a.pdf','a.pdf','pdf','https://example.org/','2026-12-01','complete')).lastrowid
            d2=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",(crawl['id'],'https://example.org/b.txt','b.txt','txt','https://example.org/','2026-12-01','complete')).lastrowid
            c1=db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?)",(d1,'paragraph','CSR grant funding notice',1,'https://example.org/a.pdf','pymupdf','2026-12-01','k1')).lastrowid
            c2=db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?)",(d2,'paragraph','CSR grant funding notice',None,'https://example.org/b.txt','native','2026-12-01','k2')).lastrowid
            db.execute("INSERT INTO document_search(document_id,content_id,crawl_id,content_type,location,title,body) VALUES(?,?,?,?,?,?,?)",(d1,c1,crawl['id'],'paragraph','page:1','a.pdf','CSR grant funding notice'))
            db.execute("INSERT INTO document_search(document_id,content_id,crawl_id,content_type,location,title,body) VALUES(?,?,?,?,?,?,?)",(d2,c2,crawl['id'],'paragraph','document','b.txt','CSR grant funding notice'))
        pdf_only=api.document_search(crawl['id'],q='CSR grant',file_type='pdf',limit=20,offset=0)['items']
        self.assertEqual(len(pdf_only),1)
        self.assertEqual(pdf_only[0]['file_type'],'pdf')



if __name__=='__main__':unittest.main()
