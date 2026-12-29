import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import fitz
import openpyxl
from docx import Document
from pptx import Presentation
from backend.app.database.store import Store, timestamp
from backend.app.services.document_processor import DocumentProcessor

class DocumentExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'test.sqlite3')
        self.store.create_crawl('doc-test','https://example.org','example.org',{'ocrEnabled':False,'maxDocumentBytes':1000000})
        with self.store.connect() as db:
            cur=db.execute('INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at) VALUES(?,?,?,?,?,?)',('doc-test','https://example.org/report.pdf','report.pdf','pdf','https://example.org/schemes',timestamp()))
            self.document_id=cur.lastrowid
    def tearDown(self):self.tmp.cleanup()
    def ingest(self,extension,body):
        with self.store.connect() as db:db.execute('UPDATE documents SET file_type=?,filename=? WHERE id=?',(extension,'fixture.'+extension,self.document_id))
        class Headers:
            def get(self,key,default=None):return {'pdf':b'application/pdf','xlsx':b'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','docx':b'application/vnd.openxmlformats-officedocument.wordprocessingml.document','pptx':b'application/vnd.openxmlformats-officedocument.presentationml.presentation','csv':b'text/csv','txt':b'text/plain'}.get(extension,b'application/octet-stream') if key=='Content-Type' else default
        response=SimpleNamespace(body=body,status=200,headers=Headers())
        DocumentProcessor(self.store,Path(self.tmp.name)/'documents').download_and_process(self.document_id,response)
    def test_pdf_pages_tables_and_links_are_preserved(self):
        pdf=fitz.open();page=pdf.new_page();page.insert_text((72,72),'Eligibility requirements for rural applicants')
        for y in (120,150,180):page.draw_line((80,y),(300,y),color=(0,0,0),width=1)
        for x in (80,180,300):page.draw_line((x,120),(x,180),color=(0,0,0),width=1)
        page.insert_text((90,140),'Scheme');page.insert_text((190,140),'Amount');page.insert_text((90,170),'Farm aid');page.insert_text((190,170),'500')
        page.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(72,80,200,100),'uri':'https://example.org/apply'})
        pdf.new_page().insert_text((72,72),'Page two application deadline');body=pdf.tobytes();pdf.close()
        self.ingest('pdf',body)
        with self.store.connect() as db:
            pages=db.execute('SELECT page_number,text,extraction_method FROM document_pages WHERE document_id=? ORDER BY page_number',(self.document_id,)).fetchall()
            self.assertEqual([r['page_number'] for r in pages],[1,2]);self.assertIn('Eligibility',pages[0]['text'])
            links=db.execute('SELECT text FROM document_content WHERE document_id=? AND content_type="hyperlink"',(self.document_id,)).fetchall();self.assertTrue(any('example.org/apply' in r['text'] for r in links))
            table=db.execute('SELECT table_json FROM document_tables WHERE document_id=?',(self.document_id,)).fetchone();self.assertIn('Farm aid',table['table_json']);self.assertIn('Amount',table['table_json'])
            self.assertEqual(db.execute('SELECT extraction_status FROM documents WHERE id=?',(self.document_id,)).fetchone()[0],'complete')
    def test_xlsx_formula_hidden_sheet_and_csv_rows(self):
        book=openpyxl.Workbook();sheet=book.active;sheet.title='Awards';sheet.append(['Program','Amount']);sheet.append(['Farm support',1000]);sheet['C2']='=B2*2';book.create_sheet('Archive').sheet_state='hidden';stream=io.BytesIO();book.save(stream)
        self.ingest('xlsx',stream.getvalue())
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM spreadsheet_sheets WHERE document_id=?',(self.document_id,)).fetchone()[0],2)
            self.assertTrue(db.execute('SELECT row_json FROM spreadsheet_rows WHERE document_id=? AND row_number=2',(self.document_id,)).fetchone()[0].find('=B2*2')>=0)
        with self.store.connect() as db:
            db.execute('DELETE FROM document_content WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_search WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_tables WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM spreadsheet_rows WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM spreadsheet_sheets WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM spreadsheet_workbooks WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_metadata WHERE document_id=?',(self.document_id,));db.execute('UPDATE documents SET file_type="csv",filename="fixture.csv",sha256=NULL,storage_path=NULL WHERE id=?',(self.document_id,))
        self.ingest('csv','Name;Amount\nScholarship;500'.encode('cp1252'))
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM spreadsheet_rows WHERE document_id=?',(self.document_id,)).fetchone()[0],2)
    def test_docx_pptx_and_searchable_source_records(self):
        doc=Document();doc.add_heading('Application procedure',level=1);doc.add_paragraph('Submit the completed form by the deadline.');doc.add_table(rows=2,cols=2).cell(0,0).text='Eligibility';buffer=io.BytesIO();doc.save(buffer);self.ingest('docx',buffer.getvalue())
        with self.store.connect() as db:self.assertGreater(db.execute('SELECT COUNT(*) FROM document_content WHERE document_id=?',(self.document_id,)).fetchone()[0],1)
        with self.store.connect() as db:
            db.execute('DELETE FROM document_search WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_content WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_tables WHERE document_id=?',(self.document_id,));db.execute('DELETE FROM document_metadata WHERE document_id=?',(self.document_id,));db.execute('UPDATE documents SET file_type="pptx",filename="fixture.pptx",sha256=NULL,storage_path=NULL WHERE id=?',(self.document_id,))
        deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[5]);slide.shapes.title.text='Funding schedule';slide.shapes.add_textbox(0,0,100,100).text='Applications close soon';buffer=io.BytesIO();deck.save(buffer);self.ingest('pptx',buffer.getvalue())
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM document_content WHERE document_id=? AND slide_number=1',(self.document_id,)).fetchone()[0],2)
    def test_corrupted_signature_rejected_and_unsupported_reported(self):
        with self.assertRaises(ValueError):self.ingest('pdf',b'not a PDF')
        with self.assertRaises(ValueError):self.ingest('pdf',b'%PDF-'+b'x'*1_000_001)
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT extraction_status FROM documents WHERE id=?',(self.document_id,)).fetchone()[0],'failed')
        with self.store.connect() as db:db.execute('UPDATE documents SET file_type="doc" WHERE id=?',(self.document_id,))
        class Headers:
            def get(self,key,default=None):return b'application/msword'
        DocumentProcessor(self.store).download_and_process(self.document_id,SimpleNamespace(body=b'legacy word document',status=200,headers=Headers()))
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT extraction_status FROM documents WHERE id=?',(self.document_id,)).fetchone()[0],'unsupported')

    def test_selective_ocr_path_records_page_and_confidence(self):
        from PIL import Image,ImageDraw,ImageFont
        image=Image.new('RGB',(700,130),'white');draw=ImageDraw.Draw(image)
        try:font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf',32)
        except OSError:font=ImageFont.load_default()
        draw.text((20,35),'ELIGIBLE FARMERS ONLY',font=font,fill='black');stream=io.BytesIO();image.save(stream,format='PNG')
        pdf=fitz.open();page=pdf.new_page(width=700,height=130);page.insert_image(fitz.Rect(0,0,700,130),stream=stream.getvalue());body=pdf.tobytes();pdf.close()
        with self.store.connect() as db:db.execute('UPDATE crawls SET options_json=? WHERE id="doc-test"',(json.dumps({'ocrEnabled':True,'maxDocumentBytes':1000000}),))
        self.ingest('pdf',body)
        with self.store.connect() as db:
            row=db.execute('SELECT page_number,text,confidence,language FROM ocr_results WHERE document_id=?',(self.document_id,)).fetchone()
            self.assertEqual(row['page_number'],1);self.assertIn('ELIGIBLE FARMERS',row['text'].upper());self.assertEqual(row['language'],'eng');self.assertGreater(row['confidence'],50)

    def test_identical_file_is_not_processed_twice(self):
        pdf=fitz.open();pdf.new_page().insert_text((72,72),'Duplicate source');body=pdf.tobytes();pdf.close();self.ingest('pdf',body)
        with self.store.connect() as db:
            cur=db.execute('INSERT INTO documents(crawl_id,url,filename,file_type,source_page,discovered_at) VALUES(?,?,?,?,?,?)',('doc-test','https://example.org/copy.pdf','copy.pdf','pdf','https://example.org/other',timestamp()));duplicate_id=cur.lastrowid
        class Headers:
            def get(self,key,default=None):return b'application/pdf' if key=='Content-Type' else default
        DocumentProcessor(self.store,Path(self.tmp.name)/'documents').download_and_process(duplicate_id,SimpleNamespace(body=body,status=200,headers=Headers()))
        with self.store.connect() as db:
            row=db.execute('SELECT extraction_status,duplicate_of_id FROM documents WHERE id=?',(duplicate_id,)).fetchone()
            self.assertEqual(row['extraction_status'],'duplicate');self.assertEqual(row['duplicate_of_id'],self.document_id)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM document_content WHERE document_id=?',(duplicate_id,)).fetchone()[0],0)

    def test_html_document_extraction_uses_bs4(self):
        html_body=b'<html><head><title>Notice</title></head><body><h1>Grant Call</h1><p>Apply before closing date.</p></body></html>'
        with self.store.connect() as db:
            db.execute('UPDATE documents SET file_type="html",filename="notice.html" WHERE id=?',(self.document_id,))
        class Headers:
            def get(self,key,default=None):return b'text/html' if key=='Content-Type' else default
        DocumentProcessor(self.store,Path(self.tmp.name)/'documents').download_and_process(self.document_id,SimpleNamespace(body=html_body,status=200,headers=Headers()))
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT extraction_status FROM documents WHERE id=?',(self.document_id,)).fetchone()[0],'complete')
            texts=[r['text'] for r in db.execute('SELECT text FROM document_content WHERE document_id=?',(self.document_id,)).fetchall()]
            self.assertTrue(any('Grant Call' in t for t in texts))

if __name__=='__main__':unittest.main()
