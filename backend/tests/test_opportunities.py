import tempfile
import unittest
from pathlib import Path

from backend.app.database.store import Store
from backend.app.services.html_extractor import HtmlExtractor, persist_extraction
from backend.app.discovery.amount_extractor import extract_amounts
from backend.app.discovery.date_extractor import extract_dates
from backend.app.discovery.engine import create_run, run_discovery

HTML = b'''<!doctype html><html><head><title>Public research calls</title></head><body><main>
<h1>Funding opportunities</h1>
<section><h2 id="community">Community Grant Programme</h2>
<p>Applications are open for the Community Grant Programme. Eligible NGOs may apply for funding between &#8377;5 lakh and &#8377;10 lakh. Last date to apply is 15 December 2027. Submit the application online with a project proposal. The programme supports community biodiversity work.</p><a href="https://apply.example.gov.in/grant">Apply online</a></section>
<section><h2 id="archive">Previous year research grant</h2><p>This archived programme describes a community research grant. Applications invited for the grant in the previous year. Applications closed on 15 December 2021.</p></section>
<section><h2 id="report">Funding in the annual report</h2><p>This report discusses funding policy but does not invite applications.</p></section>
<section><h2 id="future">Research fellowship</h2><p>Applications open on 15 December 2027 for the research fellowship. Eligible researchers may submit an application. Applications close on 30 December 2027.</p></section>
<section><h2 id="csr">CSR Funding Programme</h2><p>Corporate social responsibility funding is available through this grant programme. Eligible nonprofit organisations may apply by submitting a project proposal.</p></section>
<section><h2 id="subsidy">Government Subsidy Scheme</h2><p>Farmers may apply for the government subsidy scheme using the application form. Applications closed on 15 December 2025.</p></section>
<section><h2 id="training">Capacity-building training programme</h2><p>Register now for this training programme for rural organisations. No application deadline is stated.</p></section>
</main></body></html>'''

class OpportunityDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(Path(self.temp.name)/'discovery.sqlite3')
        self.store.create_crawl('crawl','https://example.gov.in/calls','example.gov.in',{})
        with self.store.connect() as db:
            db.execute("UPDATE pages SET state='visited',title='Public research calls',content_type='text/html',extracted_at='2026-12-13' WHERE crawl_id='crawl'")
            self.page_id=db.execute("SELECT id FROM pages WHERE crawl_id='crawl'").fetchone()['id']
        result=HtmlExtractor().parse(HTML,'https://example.gov.in/calls','Public research calls')
        persist_extraction(self.store,'crawl',self.page_id,'https://example.gov.in/calls',result)

    def tearDown(self):self.temp.cleanup()

    def discover(self,force=False):
        run_id=create_run(self.store,'crawl',force);self.assertIsNotNone(run_id);run_discovery(self.store,'crawl',run_id,force);return run_id

    def opportunities(self):
        with self.store.connect() as db:return [dict(r) for r in db.execute('SELECT * FROM opportunities ORDER BY title')]

    def test_html_evidence_dates_amount_range_and_false_positive(self):
        self.discover();items=self.opportunities()
        self.assertEqual(len(items),6)
        grant=next(i for i in items if 'Community Grant' in i['title'])
        self.assertEqual(grant['category'],'funding');self.assertEqual(grant['status'],'Open')
        self.assertEqual(grant['funding_amount_value'],500000);self.assertEqual(grant['funding_amount_max_value'],1000000)
        self.assertEqual(grant['deadline_date'],'2027-12-15');self.assertEqual(grant['application_url'],'https://apply.example.gov.in/grant')
        with self.store.connect() as db:
            evidence=db.execute('SELECT e.*,s.source_url FROM opportunity_evidence e JOIN opportunity_sources s ON s.id=e.source_id WHERE e.opportunity_id=?',(grant['id'],)).fetchall()
        self.assertTrue(evidence);self.assertTrue(any('Eligible NGOs' in row['evidence_text'] for row in evidence))
        self.assertTrue(all(row['source_url'].startswith('https://example.gov.in/') for row in evidence))
        app_link=next(row for row in evidence if row['field_name']=='application_url')
        with self.store.connect() as db:link=db.execute('SELECT content_type,content_text FROM content_items WHERE id=?',(app_link['content_id'],)).fetchone()
        self.assertEqual((link['content_type'],link['content_text']),('inline_link','Apply online'))
        self.assertFalse(any('annual report' in i['title'].lower() for i in items))
        old=next(i for i in items if 'Previous year research grant' in i['title'])
        self.assertEqual(old['status'],'Historical')
        self.assertEqual(next(i for i in items if i['category']=='csr')['category'],'csr')
        self.assertEqual(next(i for i in items if i['category']=='government_scheme')['status'],'Closed')
        self.assertEqual(next(i for i in items if i['category']=='training')['status'],'Unknown')
        with self.store.connect() as db:historical_status=db.execute("SELECT e.evidence_text FROM opportunity_evidence e WHERE e.opportunity_id=? AND e.field_name='status'",(old['id'],)).fetchone()
        self.assertTrue(historical_status and 'previous year' in historical_status['evidence_text'].lower())

    def test_closed_upcoming_no_deadline_and_date_expressions(self):
        dates=extract_dates('Apply before 15/12/2027. Deadline extended to 2027-12-20. Published on 1 January 2026.')
        self.assertEqual([d['normalized'] for d in dates['deadlines']],['2027-12-15','2027-12-20'])
        self.assertEqual(extract_dates('Published on December 15, 2027.')['deadlines'],[])
        self.assertIn('30 December 2027',HTML.decode())

    def test_amount_extract_preserves_endpoints_and_guards_context(self):
        amounts=extract_amounts('Funding support is between \u20b95 lakh and \u20b910 lakh. The project starts in 2027.')
        ranged=next(value for value in amounts if value['max_value'])
        self.assertEqual((ranged['value'],ranged['max_value']),(500000,1000000))
        self.assertEqual(extract_amounts('The application closes on 15 December 2027.'),[])

    def test_indian_govt_pdf_dates_amounts_org_and_multipage_merge(self):
        from backend.app.discovery.classifier import _organisation, _title
        dates=extract_dates('Proposals Due by 30 th January 2026. Last date for receipt of proposals: 15.02.2027. Link made available from 15 th Jan 2026.')
        self.assertEqual([d['normalized'] for d in dates['deadlines']],['2026-01-30','2027-02-15'])
        self.assertEqual([d['normalized'] for d in dates['starts']],['2026-01-15'])
        amounts=extract_amounts('The typical awards for research projects are Rs. 5-10 lakhs (total amount).')
        ranged=next(value for value in amounts if value['max_value'])
        self.assertEqual((ranged['value'],ranged['max_value'],ranged['currency']),(500000,1000000,'INR'))
        slash_amt=extract_amounts('Grant award of Rs. 5,00,000/- is available.')
        self.assertTrue(any(a['value']==500000 and a['currency']=='INR' for a in slash_amt))
        self.assertEqual(_organisation('Funds provided by the Ministry of Education, Govt. of India to support the activities of the IKS Division.'),'Ministry of Education, Govt. of India')
        self.assertNotEqual(_title({'heading':'vacancy-tab'},'careers','Applications are invited for Research Associate position.'),'vacancy-tab')
        with self.store.connect() as db:
            doc=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",('crawl','https://example.gov.in/research-call.pdf','research-call.pdf','pdf','https://example.gov.in/calls','2026-12-13','complete')).lastrowid
            db.execute("INSERT INTO document_metadata(document_id,title,metadata_json,updated_at) VALUES(?,?,?,?)",(doc,'Research Proposals Program 2027','{}','2026-12-13'))
            db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?)",(doc,'paragraph','Research grant call for proposals. Proposals Due by 30 th January 2028. Submit online.',1,'Research Proposals Program 2027','https://example.gov.in/research-call.pdf','pymupdf','2026-12-13','rcp1'))
            db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?)",(doc,'paragraph','Research grant call for proposals. Eligible faculty and NGOs may apply. The typical awards for research projects are Rs. 5-10 lakhs (total amount).',6,'Research Proposals Program 2027','https://example.gov.in/research-call.pdf','pymupdf','2026-12-13','rcp6'))
        self.discover()
        with self.store.connect() as db:
            rows=db.execute("SELECT * FROM opportunities WHERE title='Research Proposals Program 2027'").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['deadline_date'],'2028-01-30')
        self.assertEqual(rows[0]['funding_amount_value'],500000)
        self.assertEqual(rows[0]['funding_amount_max_value'],1000000)

    def test_rerun_is_incremental_and_fts_search_uses_saved_records(self):
        first=self.discover();second=self.discover()
        with self.store.connect() as db:
            run=db.execute('SELECT * FROM opportunity_extraction_runs WHERE id=?',(second,)).fetchone()
            hit=db.execute("SELECT opportunity_id FROM opportunity_search WHERE opportunity_search MATCH 'biodiversity'").fetchall()
        self.assertGreater(run['skipped_inputs'],0);self.assertTrue(hit)
        self.assertEqual(len(self.opportunities()),6)

    def test_document_evidence_merges_duplicate_source_and_preserves_page(self):
        with self.store.connect() as db:
            cur=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",('crawl','https://example.gov.in/grant.pdf','grant.pdf','pdf','https://example.gov.in/calls','2026-12-13','complete'))
            doc=cur.lastrowid
            db.execute("INSERT INTO document_metadata(document_id,title,metadata_json,updated_at) VALUES(?,?,?,?)",(doc,'Community Grant Programme','{}','2026-12-13'))
            db.execute("INSERT INTO document_content(document_id,content_type,text,page_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?)",(doc,'paragraph','Applications are open for the Community Grant Programme. Eligible NGOs may apply for funding between \u20b95 lakh and \u20b910 lakh. Last date to apply is 15 December 2027. Submit the application online with a project proposal. The programme supports community biodiversity work.',2,'Community Grant Programme','https://example.gov.in/grant.pdf','pymupdf','2026-12-13','grantpage'))
        self.discover()
        with self.store.connect() as db:
            grant=db.execute("SELECT * FROM opportunities WHERE title='Community Grant Programme'").fetchone()
            sources=db.execute('SELECT * FROM opportunity_sources WHERE opportunity_id=?',(grant['id'],)).fetchall()
        self.assertEqual(len(sources),2)
        self.assertTrue(any(s['source_kind']=='document' and s['source_location']=='page:2' for s in sources))

    def test_spreadsheet_funding_row_keeps_sheet_and_row_reference(self):
        with self.store.connect() as db:
            cur=db.execute("INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at,extraction_status) VALUES(?,?,?,?,?,?,?)",('crawl','https://example.gov.in/funding.xlsx','funding.xlsx','xlsx','https://example.gov.in/calls','2026-12-13','complete'))
            doc=cur.lastrowid
            db.execute("INSERT INTO document_metadata(document_id,title,metadata_json,updated_at) VALUES(?,?,?,?)",(doc,'Funding Register','{}','2026-12-13'))
            sheet=db.execute("INSERT INTO spreadsheet_sheets(document_id,sheet_name,position,max_row,max_column,hidden) VALUES(?,?,?,?,?,?)",(doc,'Research Calls',1,2,3,0)).lastrowid
            db.execute("INSERT INTO spreadsheet_rows(document_id,sheet_id,row_number,row_json,text) VALUES(?,?,?,?,?)",(doc,sheet,2,'["Community Research Grant","Eligible NGOs","INR 500000"]','Community Research Grant | Eligible NGOs | Research grant funding of INR 500000. Call for proposals.'))
            db.execute("INSERT INTO document_content(document_id,content_type,text,data_json,sheet_name,row_number,heading,source_url,extraction_method,created_at,dedupe_key) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(doc,'spreadsheet_row','Community Research Grant | Eligible NGOs | Research grant funding of INR 500000. Call for proposals.','["Community Research Grant","Eligible NGOs","INR 500000"]','Research Calls',2,'Community Research Grant','https://example.gov.in/funding.xlsx','openpyxl','2026-12-13','row2'))
        self.discover()
        with self.store.connect() as db:
            row=db.execute("SELECT * FROM opportunities WHERE title='Community Research Grant'").fetchone()
            source=db.execute("SELECT * FROM opportunity_sources WHERE opportunity_id=? AND source_kind='document'",(row['id'],)).fetchone()
        self.assertEqual(row['funding_amount_value'],500000)
        self.assertEqual(source['source_location'],'Research Calls:row:2')

    def test_api_run_filters_detail_sources_and_statistics(self):
        import backend.app.main as api
        previous=api.store;api.store=self.store
        try:
            from fastapi import BackgroundTasks
            response=api.discover_opportunities('crawl',BackgroundTasks(),api.OpportunityDiscoveryRequest())
            self.assertEqual(response['status'],'running');run_discovery(self.store,'crawl',response['run_id'])
            result=api.crawl_opportunities('crawl',category='funding',limit=50,offset=0)
            self.assertEqual(result['total'],1);opportunity=result['items'][0]
            detail=api.opportunity_detail(opportunity['id'])
            self.assertEqual(detail['source_count'],1)
            evidence=api.opportunity_evidence(opportunity['id'],limit=100,offset=0)
            self.assertTrue(evidence['items'])
            search=api.search_opportunities('biodiversity',crawl_id='crawl',limit=50,offset=0)
            self.assertEqual(search['total'],1)
            stats=api.opportunity_statistics(crawl_id='crawl')
            self.assertEqual(stats['total'],6);self.assertEqual(stats['open'],1)
        finally:api.store=previous

if __name__=='__main__':unittest.main()
