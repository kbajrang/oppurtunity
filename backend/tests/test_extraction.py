import tempfile
import unittest
from pathlib import Path
from backend.app.database.store import Store
from backend.app.services.html_extractor import HtmlExtractor,persist_extraction

FIXTURE=b'''<!doctype html><html lang="en"><head><title>Public schemes</title><meta name="description" content="Active assistance programmes"><meta name="keywords" content="grant, agriculture"><link rel="canonical" href="https://example.org/schemes"></head><body>
<nav aria-label="breadcrumb"><ol><li><a href="/">Home</a></li><li aria-current="page">Schemes</li></ol></nav>
<main><h1 id="schemes">Schemes</h1><h2 id="agri">Agricultural support</h2><p>Applications close on 30 June 2027. Contact <a href="mailto:help@example.org">help@example.org</a> for details.</p>
<ul><li>Farmer support</li><li>Seed grants</li></ul><blockquote>Public assistance information</blockquote><strong>Important notice</strong>
<table id="funding"><caption>Funding rates</caption><thead><tr><th>Scheme</th><th>Amount</th></tr></thead><tbody><tr><td>Seed support</td><td><a href="/apply">Up to 5000</a></td></tr></tbody></table>
<details id="eligibility"><summary>Eligibility criteria</summary><p>Open to small farms.</p></details>
<div role="tablist"><button role="tab" id="tab-a" aria-controls="panel-a" aria-selected="true">Overview</button><button role="tab" id="tab-b" aria-controls="panel-b" aria-selected="false">Documents</button></div><div role="tabpanel" id="panel-a">Programme overview details</div><div role="tabpanel" id="panel-b">Identity proof and land record</div>
<nav class="menu"><a href="/nested">Nested menu link</a></nav><iframe title="Circular" src="/circular"></iframe><address>42 Public Road, Sample City</address></main></body></html>'''

class ExtractionTests(unittest.TestCase):
    def test_structured_html_and_relationships_are_preserved(self):
        result=HtmlExtractor().parse(FIXTURE,'https://example.org/schemes','Public schemes')
        meta=result['meta'];items=result['items']
        self.assertEqual(meta['title'],'Public schemes');self.assertEqual(meta['description'],'Active assistance programmes')
        self.assertEqual(meta['canonical_url'],'https://example.org/schemes');self.assertEqual(meta['language'],'en')
        self.assertEqual(meta['breadcrumbs'],['Home','Schemes'])
        table=next(item for item in items if item['type']=='table')
        self.assertEqual(table['data']['caption'],'Funding rates');self.assertEqual(table['data']['headers'],[['Scheme','Amount']])
        self.assertEqual(table['data']['rows'][1][1]['links'][0]['url'],'https://example.org/apply')
        headings=[item for item in items if item['type']=='heading']
        self.assertEqual(items[headings[1]['parent_index']]['text'],'Schemes')
        self.assertEqual(next(item for item in items if item['type']=='accordion')['data']['label'],'Eligibility criteria')
        tabs=[item for item in items if item['type']=='tab']
        self.assertEqual(len(tabs),2);self.assertIn('Identity proof',tabs[1]['data']['content'])
        self.assertTrue(any(item['type']=='embedded_resource' for item in items))
        self.assertTrue(any(item['type']=='email' and 'help@example.org' in item['text'] for item in items))
        self.assertTrue(any(item['type']=='date' for item in items));self.assertTrue(any(item['type']=='address' for item in items))
        self.assertEqual(next(item for item in items if item['dom_id']=='agri')['anchor'],'https://example.org/schemes#agri')

    def test_unsafe_links_and_quote_ids_are_handled_safely(self):
        tricky=b'<html><body><h2 id="a&quot;b">Section</h2><button role="tab" aria-controls="p&quot;1">Tab</button><div id="p&quot;1">Panel content</div><a href="javascript:alert(1)">Bad link</a><a href="https://example.org/ok">Good link</a></body></html>'
        result=HtmlExtractor().parse(tricky,'https://example.org/','Safe')
        links=[item.get('original_link') for item in result['items'] if item.get('original_link')]
        self.assertIn('https://example.org/ok',links)
        self.assertFalse(any(link.lower().startswith('javascript:') for link in links))
        self.assertTrue(any(item['type']=='tab' and 'Panel content' in item['data']['content'] for item in result['items']))

    def test_persisted_content_source_search_and_status(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'extract.sqlite3');store.create_crawl('crawl','https://example.org/schemes','example.org',{'maxPages':10})
            with store.connect() as db:
                db.execute('UPDATE pages SET state="visited",title="Public schemes",content_type="text/html" WHERE crawl_id="crawl"')
                page=db.execute('SELECT id FROM pages WHERE crawl_id="crawl"').fetchone()['id']
            result=HtmlExtractor().parse(FIXTURE,'https://example.org/schemes','Public schemes')
            persist_extraction(store,'crawl',page,'https://example.org/schemes',result)
            items=store.content('crawl',limit=1000)
            self.assertTrue(items);self.assertTrue(all(item['source_url']=='https://example.org/schemes' for item in items))
            self.assertTrue(store.search_content('crawl','applications close'))
            self.assertGreater(store.extraction_status('crawl')['tables'],0)
            table=next(item for item in items if item['content_type']=='table')
            self.assertEqual(table['data']['caption'],'Funding rates')

if __name__=='__main__':unittest.main()

class DynamicFixtureHandler(__import__('http.server').server.BaseHTTPRequestHandler):
    def do_GET(self):
        body=b'''<html><body><div id="root"><button role="tab" aria-controls="panel" aria-selected="false">Details</button><div role="tabpanel" id="panel"></div><button type="button" class="accordion" aria-controls="answer" aria-expanded="false">Eligibility</button><section id="answer" hidden></section></div><script>document.querySelector('[role=tab]').addEventListener('click',()=>document.querySelector('#panel').textContent='Dynamic tab funding detail');document.querySelector('.accordion').addEventListener('click',e=>{e.currentTarget.setAttribute('aria-expanded','true');const a=document.querySelector('#answer');a.hidden=false;a.textContent='Dynamic accordion eligibility detail';});</script></body></html>'''
        self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass

class DynamicExtractionTests(unittest.TestCase):
    def test_javascript_tabs_and_accordions_are_rendered_safely(self):
        import os,threading,http.server
        from backend.app.services.dynamic_extract import needs_browser
        from backend.app.services.dynamic_page import render
        server=http.server.HTTPServer(('127.0.0.1',0),DynamicFixtureHandler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        old=os.environ.get('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS');os.environ['WEBMAP_TEST_ALLOW_PRIVATE_HOSTS']='1'
        try:
            source=f'http://127.0.0.1:{server.server_port}/'
            original=server.RequestHandlerClass.do_GET
            # Candidate HTML mirrors the server response while still asserting detector behavior.
            fixture=b'<html><body><div id="root"><button role="tab" aria-controls="panel">Details</button><div role="tabpanel" id="panel"></div><script>document.querySelector(\'#root\')</script></div></body></html>'
            self.assertTrue(needs_browser(fixture,True));self.assertFalse(needs_browser(fixture,False))
            rendered=render(source)
            extracted=HtmlExtractor().parse(rendered['html'].encode(),source)
            tabs=[item for item in extracted['items'] if item['type']=='tab']
            accordions=[item for item in extracted['items'] if item['type']=='accordion']
            self.assertTrue(any('Dynamic tab funding detail' in item['data']['content'] for item in tabs))
            self.assertTrue(any('Dynamic accordion eligibility detail' in item['data']['content'] for item in accordions))
            self.assertLessEqual(rendered['interaction_count'],20)
        finally:
            if old is None:os.environ.pop('WEBMAP_TEST_ALLOW_PRIVATE_HOSTS',None)
            else:os.environ['WEBMAP_TEST_ALLOW_PRIVATE_HOSTS']=old
            server.shutdown();thread.join(timeout=2);server.server_close()
