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



if __name__=='__main__':unittest.main()
