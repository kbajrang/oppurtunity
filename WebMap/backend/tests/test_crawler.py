import http.server
import os
import tempfile
import threading
import unittest
import io
from pathlib import Path
import fitz
import openpyxl

from backend.app.crawler.url_normalizer import normalize_url, is_internal
from backend.app.crawler.robots import RobotsPolicy
from backend.app.database.store import Store

class FixtureHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/report.pdf':
            pdf=fitz.open();pdf.new_page().insert_text((72,72),'Public grant eligibility and deadline');body=pdf.tobytes();pdf.close()
            self.send_response(200);self.send_header('Content-Type','application/pdf');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
        if self.path=='/budget.xlsx':
            book=openpyxl.Workbook();sheet=book.active;sheet.append(['Program','Amount']);sheet.append(['Farm support',750]);buffer=io.BytesIO();book.save(buffer);body=buffer.getvalue()
            self.send_response(200);self.send_header('Content-Type','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
        if self.path == '/robots.txt':
            body=f'User-agent: *\nAllow: /\nDisallow: /blocked\nSitemap: http://127.0.0.1:{self.server.server_port}/sitemap-index.xml\n'.encode();self.send_response(200);self.send_header('Content-Type','text/plain');self.end_headers();self.wfile.write(body);return
        if self.path == '/sitemap-index.xml':
            body=f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>http://127.0.0.1:{self.server.server_port}/sitemap.xml</loc></sitemap></sitemapindex>'.encode();self.send_response(200);self.send_header('Content-Type','application/xml');self.end_headers();self.wfile.write(body);return
        if self.path == '/sitemap.xml':
            body=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1:{self.server.server_port}/from-map</loc></url></urlset>'.encode();self.send_response(200);self.send_header('Content-Type','application/xml');self.end_headers();self.wfile.write(body);return
        if self.path == '/redirect':self.send_response(302);self.send_header('Location','/nested');self.end_headers();return
        if self.path == '/broken':self.send_response(404);self.end_headers();return
        if self.path in ('/','/nested','/from-map'):
            link='/nested' if self.path=='/' else '/'
            body=f'<html lang="en"><head><title>{self.path}</title><link rel="canonical" href="http://127.0.0.1:{self.server.server_port}{self.path}" /></head><body><h1>Fixture section</h1><p>Actual source text for crawl extraction.</p><table><caption>Fixture data</caption><tr><th>Name</th></tr><tr><td>Real row</td></tr></table><a href="{link}">Internal</a><a href="/redirect">Redirect</a><a href="/broken">Broken</a><a href="/blocked">Robots restricted</a><a href="/report.pdf">PDF</a><a href="/budget.xlsx">Excel</a><a href="https://example.net/external">External</a></body></html>'.encode()
            self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write(body);return
        self.send_response(404);self.end_headers()
    def log_message(self,*args):pass

class CrawlerUnitTests(unittest.TestCase):
    def test_normalization_fragments_tracking_and_internal_scope(self):
        self.assertEqual(normalize_url('HTTPS://Example.org/a#section'),'https://example.org/a')
        self.assertEqual(normalize_url('https://example.org/?utm_source=x&a=1'),'https://example.org/?a=1')
        self.assertEqual(normalize_url('assets\\img\\scheme\\grant.pdf','https://example.org/'),'https://example.org/assets/img/scheme/grant.pdf')
        self.assertEqual(normalize_url('https://example.org/assets%5Cimg%5Cgrant.pdf'),'https://example.org/assets/img/grant.pdf')
        self.assertEqual(normalize_url(' https://example.org/info ','https://example.org/'),'https://example.org/info')
        self.assertTrue(is_internal('https://sub.example.org/a','example.org',True))
        self.assertFalse(is_internal('https://example.net/a','example.org',True))
    def test_html_links_are_not_intercepted_as_documents(self):
        from backend.app.crawler.spider import DOC_TYPES, PROCESSABLE_DOC_TYPES
        self.assertNotIn('html',DOC_TYPES)
        self.assertNotIn('htm',DOC_TYPES)
        self.assertNotIn('html',PROCESSABLE_DOC_TYPES)
        self.assertIn('pdf',DOC_TYPES)
    def test_robots_sitemap_declarations(self):
        text='Sitemap: https://example.org/sitemap.xml\nSitemap: https://example.org/sitemap.xml'
        self.assertEqual(RobotsPolicy.sitemap_urls(text,'https://example.org/robots.txt'),['https://example.org/sitemap.xml'])
        self.assertFalse(RobotsPolicy.can_fetch('User-agent: *\nDisallow: /private','WebMapBot','https://example.org/private'))
    def test_database_persistence_and_deduplication(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Store(Path(folder)/'test.sqlite3');db.create_crawl('job','https://example.org/','example.org',{'maxPages':10})
            from backend.app.crawler.deduplication import Deduplicator
            dedup=Deduplicator(db)
            self.assertTrue(dedup.enqueue_page('job','https://example.org/a','https://example.org/',1))
            self.assertFalse(dedup.enqueue_page('job','https://example.org/a','https://example.org/',1))
            self.assertEqual(len(db.pages('job')),2)

    def test_page_limit_stops_queue_growth(self):
        from backend.app.crawler.spider import WebMapSpider
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'limit.sqlite3');store.create_crawl('limited','https://example.org/','example.org',{'maxPages':2})
            spider=WebMapSpider(crawl_id='limited',store_path=store.path)
            self.assertTrue(spider.can_queue('https://example.org/one','https://example.org/',1,True))
            self.assertFalse(spider.can_queue('https://example.org/two','https://example.org/',1,True))
            self.assertEqual(len(store.pages('limited')),2)

    def test_scrapy_crawls_fixture_sitemap_links_documents_and_errors(self):
        from backend.app.crawler import worker
        run=worker.run;worker.REQUEST_DELAY=0.25;worker.REQUEST_TIMEOUT=3
        with tempfile.TemporaryDirectory() as folder:
            server=http.server.HTTPServer(('127.0.0.1',0),FixtureHandler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            old_env=os.environ.get('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS');os.environ['WEBMAP_TEST_ALLOW_PRIVATE_HOSTS']='1'
            try:
                store=Store(Path(folder)/'crawl.sqlite3');base=f'http://127.0.0.1:{server.server_port}/'
                store.create_crawl('fixture',base,'127.0.0.1',{'maxDepth':2,'maxPages':20,'includeDocuments':True,'sameDomainOnly':True,'includeSubdomains':False,'allowExternal':False})
                run('fixture',store.path)
                crawl=store.get_crawl('fixture');pages=store.pages('fixture');docs=store.documents('fixture')
                self.assertEqual(crawl['status'],'complete')
                self.assertGreaterEqual(crawl['pages_discovered'],3,repr((pages,crawl['activity'])))
                self.assertTrue(any(p['canonical_url'] for p in pages))
                self.assertTrue(any(d['file_type']=='pdf' for d in docs))
                self.assertTrue(any(d['file_type']=='xlsx' for d in docs))
                self.assertTrue(any(d['extraction_status']=='complete' and d['page_count']==1 for d in docs if d['file_type']=='pdf'))
                self.assertTrue(any(d['extraction_status']=='complete' and d['sheet_count']==1 for d in docs if d['file_type']=='xlsx'))
                with store.connect() as db:document_text=' '.join(r['text'] or '' for d in docs for r in db.execute('SELECT text FROM document_content WHERE document_id=?',(d['id'],)).fetchall())
                self.assertIn('Public grant eligibility',document_text)
                self.assertIn('Farm support',document_text)
                extraction=store.extraction_status('fixture')
                self.assertGreater(extraction['items_total'],0)
                self.assertGreater(extraction['tables'],0)
                self.assertTrue(any('HTTP 404' in (a['message'] or '') for a in crawl['activity']))
                self.assertTrue(any('Redirect (302)' in (a['message'] or '') for a in crawl['activity']))
                self.assertFalse(any('example.net' in p['url'] for p in pages))
                self.assertFalse(any('/blocked' in p['url'] and p['state']=='visited' for p in pages))
                self.assertTrue(any(p['depth']<=2 for p in pages))
            finally:
                if old_env is None:os.environ.pop('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS',None)
                else:os.environ['WEBMAP_TEST_ALLOW_PRIVATE_HOSTS']=old_env
                server.shutdown();thread.join(timeout=2);server.server_close()

if __name__=='__main__':unittest.main()
