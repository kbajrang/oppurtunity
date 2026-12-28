import tempfile
import unittest
import os
from unittest.mock import patch
from pathlib import Path
from fastapi import HTTPException,Response
from starlette.requests import Request
import backend.app.main as api
from backend.app.database.store import Store
from backend.app.auth import issue_session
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
        self.tmp=tempfile.TemporaryDirectory();self.old_store=api.store;self.old_scheduler=api.scheduler;self.old_required=api._auth_required
        api.store=Store(Path(self.tmp.name)/'phase8.sqlite3');api.scheduler=FakeScheduler(api.store);api._auth_required=True

    def tearDown(self):
        api.store=self.old_store;api.scheduler=self.old_scheduler;api._auth_required=self.old_required;self.tmp.cleanup()

    def request(self,user_id):
        token=issue_session(user_id)
        scope={'type':'http','method':'GET','path':'/api','headers':[(b'cookie',f'webmap_session={token}'.encode())],'client':('127.0.0.1',10000),'server':('localhost',8000),'scheme':'http','query_string':b''}
        return Request(scope)

    def test_accounts_projects_and_crawl_isolation(self):
        first_response=Response();first=api.register({'email':'one@example.org','password':'correct horse battery staple'},self.request(0),first_response)
        second_response=Response();second=api.register({'email':'two@example.org','password':'another secure passphrase'},self.request(0),second_response)
        project=api.create_research_project({'name':'Water research'},self.request(first['id']))
        crawl=api.create_project_website(project['id'],CrawlCreate(url='https://example.org',maxDepth=1,maxPages=5),self.request(first['id']))
        self.assertTrue(api._owned_crawl(crawl['id'],first['id']))
        self.assertFalse(api._owned_crawl(crawl['id'],second['id']))
        self.assertEqual(api.project_websites(project['id'],self.request(first['id']))['items'][0]['domain'],'example.org')
        from backend.app.services.html_extractor import HtmlExtractor,persist_extraction
        page=api.store.pages(crawl['id'],limit=10)[0]
        extracted=HtmlExtractor().parse(b'<html><title>Water Grants</title><body><h1>Water grants</h1><p>Applications include community water conservation support.</p></body></html>','https://example.org/','Water Grants')
        persist_extraction(api.store,crawl['id'],page['id'],'https://example.org/',extracted)
        matches=api.research_search(self.request(first['id']),crawl_ids=crawl['id'],q='community water',limit=20,offset=0)['items']
        self.assertTrue(matches);self.assertIn('community water',matches[0]['text'].lower());self.assertEqual(matches[0]['source_url'],'https://example.org/')
        with self.assertRaises(HTTPException) as err:api.project_websites(project['id'],self.request(second['id']))
        self.assertEqual(err.exception.status_code,404)

    def test_report_export_and_project_csv(self):
        response=Response();user=api.register({'email':'export@example.org','password':'an export account password'},self.request(0),response)
        project=api.create_research_project({'name':'Biodiversity'},self.request(user['id']))
        self.assertEqual(api.export_project_report(project['id'],self.request(user['id']),'pdf').media_type,'application/pdf')
        self.assertEqual(api.export_project_report(project['id'],self.request(user['id']),'docx').media_type,'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        self.assertEqual(api.export_project_csv(project['id'],self.request(user['id'])).media_type,'text/csv')

    def test_local_admin_username_login_uses_hashed_password_and_session(self):
        with patch.dict(os.environ,{'WEBMAP_ADMIN_USERNAME':'Admin','WEBMAP_ADMIN_PASSWORD':'Admin123'}):
            api.store.init();api._ensure_admin_account();response=Response()
            result=api.login({'username':'Admin','password':'Admin123'},self.request(0),response)
            self.assertEqual(result['email'],'admin@webmap.local')
            self.assertIn('webmap_session=',response.headers.get('set-cookie',''))
            with self.assertRaises(HTTPException) as err:
                api.login({'username':'Admin','password':'wrong'},self.request(0),Response())
            self.assertEqual(err.exception.status_code,401)


if __name__=='__main__':unittest.main()
