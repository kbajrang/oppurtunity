import tempfile
import unittest
from pathlib import Path

from backend.app.database.store import Store
from backend.app.services.html_extractor import HtmlExtractor, persist_extraction
from backend.app.discovery.engine import create_run, run_discovery
from backend.app.graph.graph_builder import GraphBuilder, get_nodes, get_edges, neighborhood, initial_graph

HTML=b'''<!doctype html><html><head><title>Public calls</title></head><body><nav><a href="/programmes">Programmes</a><a href="https://outside.example.org">External resource</a></nav><main><h1>Funding opportunities</h1><section><h2 id="community">Community Grant Programme</h2><p>Applications are open for the Community Grant Programme. Eligible NGOs may apply for funding between &#8377;5 lakh and &#8377;10 lakh. Last date to apply is 15 December 2027. Submit the application online with a project proposal.</p><table><caption>Funding levels</caption><tr><th>Type</th><th>Amount</th></tr><tr><td>Community</td><td>INR 500000</td></tr></table></section></main></body></html>'''

class WebsiteGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(Path(self.temp.name)/'graph.sqlite3')
        self.store.create_crawl('crawl','https://example.gov.in/','example.gov.in',{})
        with self.store.connect() as db:
            db.execute("UPDATE pages SET state='visited',title='Public calls',content_type='text/html' WHERE crawl_id='crawl'")
            self.page_id=db.execute("SELECT id FROM pages WHERE crawl_id='crawl'").fetchone()['id']
        result=HtmlExtractor().parse(HTML,'https://example.gov.in/','Public calls')
        persist_extraction(self.store,'crawl',self.page_id,'https://example.gov.in/',result)
        with self.store.connect() as db:
            db.execute("INSERT INTO pages(crawl_id,url,title,parent_url,depth,discovered_at,state,is_internal) VALUES(?,?,?,?,?,?,?,?)",('crawl','https://example.gov.in/programmes','Programmes','https://example.gov.in/',1,'2026-12-14','visited',1))
            doc=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",('crawl','https://example.gov.in/grant.pdf','grant.pdf','pdf','https://example.gov.in/','2026-12-14','complete')).lastrowid
            db.execute("INSERT INTO document_metadata(document_id,title,page_count,metadata_json,updated_at) VALUES(?,?,?,?,?)",(doc,'Community Grant Programme guidelines',2,'{}','2026-12-14'))
            db.execute("INSERT INTO document_pages(document_id,page_number,text,extraction_method) VALUES(?,?,?,?)",(doc,2,'Eligible NGOs may apply.','pymupdf'))
            db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?)",(doc,'paragraph','Community Grant Programme. Apply with an eligible project proposal.',2,'Eligibility','https://example.gov.in/grant.pdf','pymupdf','2026-12-14','p2'))
        run=create_run(self.store,'crawl',False);run_discovery(self.store,'crawl',run,False)

    def tearDown(self):self.temp.cleanup()

    def build(self):
        builder=GraphBuilder(self.store);run=builder.create_run('crawl');self.assertIsNotNone(run);return builder.rebuild('crawl',run)

    def test_graph_nodes_edges_provenance_and_source_relationships(self):
        result=self.build();self.assertEqual(result['status'],'complete');self.assertGreater(result['node_count'],5);self.assertGreater(result['edge_count'],4)
        nodes=get_nodes(self.store,'crawl',limit=500)['items'];types={n['node_type'] for n in nodes}
        self.assertTrue({'website','page','navigation','heading','table','document','pdf_page','opportunity','evidence','external_reference'}<=types)
        edges=get_edges(self.store,'crawl',limit=1000)['items']
        self.assertTrue(all(e['origin_type'] and e['origin_id'] and e['relationship_method'] and e['source_url'] for e in edges))
        self.assertTrue(any(e['edge_type']=='HAS_EVIDENCE' and e['origin_type']=='opportunity_evidence' for e in edges))
        self.assertTrue(any(e['edge_type']=='LINKS_TO' and e['relationship_method']=='discovered_document_source_page' for e in edges))
        grant=next(n for n in nodes if n['node_type']=='opportunity' and 'Community Grant' in n['label'])
        hood=neighborhood(self.store,'crawl',grant['id'],1,limit=50)
        self.assertTrue(any(n['node_type']=='evidence' for n in hood['nodes']))
        self.assertTrue(any(n['node_type']=='document' for n in nodes))

    def test_search_views_and_rebuild_are_repeatable(self):
        first=self.build();second=self.build();self.assertEqual(first['node_count'],second['node_count']);self.assertEqual(first['edge_count'],second['edge_count'])
        self.assertEqual(get_nodes(self.store,'crawl',query='Community Grant',limit=20)['total']>=1,True)
        self.assertEqual(initial_graph(self.store,'crawl','hierarchy',100)['view'],'hierarchy')
        self.assertEqual(initial_graph(self.store,'crawl','relationships',100)['view'],'relationships')
        opportunity_view=initial_graph(self.store,'crawl','opportunities',100)
        self.assertEqual(opportunity_view['view'],'opportunities');self.assertTrue(any(n['node_type']=='opportunity' for n in opportunity_view['nodes']))

    def test_node_type_and_edge_filters(self):
        self.build();self.assertTrue(all(n['node_type']=='document' for n in get_nodes(self.store,'crawl','document',limit=50)['items']))
        result=initial_graph(self.store,'crawl','hierarchy',100,edge_type='CONTAINS')
        self.assertTrue(all(e['edge_type']=='CONTAINS' for e in result['edges']))

    def test_graph_api_endpoints_serve_actual_records_and_filters(self):
        self.build()
        import backend.app.main as api
        previous=api.store;api.store=self.store
        try:
            hierarchy=api.crawl_graph('crawl',view='hierarchy',limit=100)
            self.assertEqual(hierarchy['status'],'complete');self.assertTrue(hierarchy['nodes'])
            opportunities=api.crawl_graph('crawl',view='opportunities',limit=100)
            self.assertTrue(any(node['node_type']=='opportunity' for node in opportunities['nodes']))
            search=api.graph_nodes('crawl',q='Community Grant',limit=20,offset=0)
            self.assertTrue(search['items'])
            detail=api.graph_node_detail('crawl',search['items'][0]['id'])
            self.assertIn('relationships',detail)
            stats=api.graph_statistics('crawl')
            self.assertGreater(stats['node_count'],0)
            self.assertGreater(stats['edge_count'],0)
            self.assertEqual(api.graph_neighborhood('crawl',search['items'][0]['id'],depth=1,node_type=None,edge_type=None,limit=50)['center_id'],search['items'][0]['id'])
        finally:api.store=previous

if __name__=='__main__':unittest.main()
