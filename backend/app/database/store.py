import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional
from backend.app.config import DATABASE_PATH


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path=None):
        self.path = str(path or DATABASE_PATH)
        self.init()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def init(self):
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS crawls (
              id TEXT PRIMARY KEY, start_url TEXT NOT NULL, domain TEXT NOT NULL,
              options_json TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'discovery',
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL, finished_at TEXT,
              worker_pid INTEGER,
              pages_discovered INTEGER NOT NULL DEFAULT 0, documents_discovered INTEGER NOT NULL DEFAULT 0,
              errors_count INTEGER NOT NULL DEFAULT 0, last_error TEXT
              ,extracted_count INTEGER NOT NULL DEFAULT 0,tables_discovered INTEGER NOT NULL DEFAULT 0,
              interactive_discovered INTEGER NOT NULL DEFAULT 0,embedded_discovered INTEGER NOT NULL DEFAULT 0,
              owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL COLLATE NOCASE UNIQUE,
              password_hash TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_projects (
              id INTEGER PRIMARY KEY AUTOINCREMENT, owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_research_projects_owner ON research_projects(owner_user_id,updated_at);
            CREATE TABLE IF NOT EXISTS research_project_crawls (
              project_id INTEGER NOT NULL REFERENCES research_projects(id) ON DELETE CASCADE,
              crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              added_at TEXT NOT NULL, PRIMARY KEY(project_id,crawl_id)
            );
            CREATE INDEX IF NOT EXISTS idx_project_crawls_crawl ON research_project_crawls(crawl_id);
            CREATE TABLE IF NOT EXISTS schema_migrations (
              version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pages (
              id INTEGER PRIMARY KEY AUTOINCREMENT, crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              url TEXT NOT NULL, title TEXT, status_code INTEGER, content_type TEXT, parent_url TEXT,
              depth INTEGER NOT NULL DEFAULT 0, discovered_at TEXT NOT NULL, canonical_url TEXT,
              redirect_url TEXT, language TEXT, is_internal INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'queued',
              extracted_at TEXT,
              UNIQUE(crawl_id,url)
            );
            CREATE INDEX IF NOT EXISTS idx_pages_crawl_state ON pages(crawl_id,state);
            CREATE TABLE IF NOT EXISTS documents (
              id INTEGER PRIMARY KEY AUTOINCREMENT, crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              url TEXT NOT NULL, filename TEXT NOT NULL, file_type TEXT NOT NULL, source_page TEXT,
              discovered_at TEXT NOT NULL, content_type TEXT, content_length INTEGER,
              UNIQUE(crawl_id,url)
            );
            CREATE INDEX IF NOT EXISTS idx_documents_crawl ON documents(crawl_id);
            CREATE TABLE IF NOT EXISTS document_metadata (
              document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
              title TEXT,author TEXT,creation_date TEXT,page_count INTEGER,sheet_count INTEGER,slide_count INTEGER,
              metadata_json TEXT NOT NULL DEFAULT '{}',updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS document_pages (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              page_number INTEGER NOT NULL,text TEXT NOT NULL,extraction_method TEXT NOT NULL,ocr_confidence REAL,
              UNIQUE(document_id,page_number)
            );
            CREATE TABLE IF NOT EXISTS document_content (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              content_type TEXT NOT NULL,text TEXT,data_json TEXT,page_number INTEGER,sheet_name TEXT,row_number INTEGER,
              slide_number INTEGER,heading TEXT,source_url TEXT NOT NULL,extraction_method TEXT NOT NULL,
              created_at TEXT NOT NULL,dedupe_key TEXT NOT NULL,UNIQUE(document_id,dedupe_key)
            );
            CREATE INDEX IF NOT EXISTS idx_doc_content_loc ON document_content(document_id,page_number,sheet_name,row_number,slide_number);
            CREATE TABLE IF NOT EXISTS document_tables (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              caption TEXT,table_json TEXT NOT NULL,page_number INTEGER,sheet_name TEXT,slide_number INTEGER,
              UNIQUE(document_id,page_number,sheet_name,slide_number,caption)
            );
            CREATE TABLE IF NOT EXISTS spreadsheet_workbooks (
              document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
              workbook_name TEXT NOT NULL,sheet_count INTEGER NOT NULL,metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS spreadsheet_sheets (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              sheet_name TEXT NOT NULL,position INTEGER NOT NULL,max_row INTEGER,max_column INTEGER,hidden INTEGER NOT NULL DEFAULT 0,
              merged_cells_json TEXT NOT NULL DEFAULT '[]',UNIQUE(document_id,sheet_name)
            );
            CREATE TABLE IF NOT EXISTS spreadsheet_rows (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              sheet_id INTEGER NOT NULL REFERENCES spreadsheet_sheets(id) ON DELETE CASCADE,row_number INTEGER NOT NULL,
              row_json TEXT NOT NULL,text TEXT NOT NULL,UNIQUE(sheet_id,row_number)
            );
            CREATE TABLE IF NOT EXISTS ocr_results (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              page_number INTEGER NOT NULL,text TEXT NOT NULL,language TEXT NOT NULL,confidence REAL,created_at TEXT NOT NULL,
              UNIQUE(document_id,page_number)
            );
            CREATE TABLE IF NOT EXISTS document_processing_errors (
              id INTEGER PRIMARY KEY AUTOINCREMENT,document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              stage TEXT NOT NULL,message TEXT NOT NULL,created_at TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS document_search USING fts5(document_id UNINDEXED,content_id UNINDEXED,crawl_id UNINDEXED,content_type UNINDEXED,location UNINDEXED,title,body,tokenize='unicode61');
            CREATE TABLE IF NOT EXISTS crawl_errors (
              id INTEGER PRIMARY KEY AUTOINCREMENT, crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              url TEXT, message TEXT NOT NULL, status_code INTEGER, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS crawl_activity (
              id INTEGER PRIMARY KEY AUTOINCREMENT, crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              kind TEXT NOT NULL, message TEXT NOT NULL, url TEXT, created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_activity_crawl ON crawl_activity(crawl_id,id);
            CREATE TABLE IF NOT EXISTS extracted_pages (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,meta_json TEXT NOT NULL,
              extracted_at TEXT NOT NULL,method TEXT NOT NULL,UNIQUE(crawl_id,page_id)
            );
            CREATE TABLE IF NOT EXISTS content_items (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,parent_content_id INTEGER REFERENCES content_items(id) ON DELETE CASCADE,
              content_type TEXT NOT NULL,heading TEXT,content_text TEXT,data_json TEXT,source_url TEXT NOT NULL,
              section_heading TEXT,dom_id TEXT,selector TEXT,source_anchor TEXT,original_link TEXT,
              extraction_method TEXT NOT NULL,extracted_at TEXT NOT NULL,dedupe_key TEXT NOT NULL,
              UNIQUE(crawl_id,page_id,dedupe_key)
            );
            CREATE INDEX IF NOT EXISTS idx_content_crawl_type ON content_items(crawl_id,content_type,id);
            CREATE INDEX IF NOT EXISTS idx_content_page ON content_items(crawl_id,page_id,id);
            CREATE INDEX IF NOT EXISTS idx_content_parent ON content_items(parent_content_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS content_search USING fts5(content_id UNINDEXED,crawl_id UNINDEXED,content_type UNINDEXED,heading,body,tokenize='unicode61');
            CREATE TABLE IF NOT EXISTS opportunity_categories (
              category_id TEXT PRIMARY KEY,label TEXT NOT NULL,description TEXT NOT NULL,keywords_json TEXT NOT NULL,updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS opportunity_rules (
              rule_id TEXT PRIMARY KEY,description TEXT NOT NULL,registry_version INTEGER NOT NULL,updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS opportunity_extraction_runs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              status TEXT NOT NULL,force_reprocess INTEGER NOT NULL DEFAULT 0,started_at TEXT NOT NULL,finished_at TEXT,
              total_inputs INTEGER NOT NULL DEFAULT 0,processed_inputs INTEGER NOT NULL DEFAULT 0,skipped_inputs INTEGER NOT NULL DEFAULT 0,
              candidates_found INTEGER NOT NULL DEFAULT 0,opportunities_written INTEGER NOT NULL DEFAULT 0,error_count INTEGER NOT NULL DEFAULT 0,
              last_error TEXT,registry_version INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_opportunity_runs_crawl ON opportunity_extraction_runs(crawl_id,id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_opportunity_one_active_run ON opportunity_extraction_runs(crawl_id) WHERE status='running';
            CREATE TABLE IF NOT EXISTS opportunities (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              canonical_key TEXT NOT NULL,title TEXT NOT NULL,category TEXT NOT NULL,subcategory TEXT,organisation TEXT,
              description TEXT,funding_amount_original TEXT,funding_amount_value REAL,funding_amount_max_value REAL,funding_amount_range_original TEXT,currency TEXT,eligibility TEXT,
              geographic_coverage TEXT,target_beneficiaries TEXT,application_process TEXT,required_documents_json TEXT NOT NULL DEFAULT '[]',
              application_start_date TEXT,deadline_original TEXT,deadline_date TEXT,programme_duration TEXT,contact_email TEXT,contact_phone TEXT,
              application_url TEXT,status TEXT NOT NULL,confidence INTEGER NOT NULL,completeness INTEGER NOT NULL,explanation TEXT NOT NULL,
              matched_keywords_json TEXT NOT NULL,rule_ids_json TEXT NOT NULL,first_discovered_at TEXT NOT NULL,last_discovered_at TEXT NOT NULL,
              last_updated_at TEXT NOT NULL,last_run_id INTEGER REFERENCES opportunity_extraction_runs(id),
              UNIQUE(crawl_id,canonical_key)
            );
            CREATE INDEX IF NOT EXISTS idx_opportunities_crawl_category ON opportunities(crawl_id,category,status,id);
            CREATE INDEX IF NOT EXISTS idx_opportunities_deadline ON opportunities(status,deadline_date);
            CREATE INDEX IF NOT EXISTS idx_opportunities_amount ON opportunities(funding_amount_value);
            CREATE INDEX IF NOT EXISTS idx_opportunities_organisation ON opportunities(organisation);
            CREATE TABLE IF NOT EXISTS opportunity_sources (
              id INTEGER PRIMARY KEY AUTOINCREMENT,opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
              crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,source_kind TEXT NOT NULL,html_content_id INTEGER REFERENCES content_items(id) ON DELETE SET NULL,
              document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,document_content_id INTEGER REFERENCES document_content(id) ON DELETE SET NULL,
              source_url TEXT NOT NULL,parent_page_url TEXT,source_title TEXT,source_location TEXT,section_heading TEXT,extraction_method TEXT,
              document_type TEXT,source_fingerprint TEXT NOT NULL,discovered_at TEXT NOT NULL,UNIQUE(crawl_id,source_fingerprint)
            );
            CREATE INDEX IF NOT EXISTS idx_opp_sources_opp ON opportunity_sources(opportunity_id,id);
            CREATE INDEX IF NOT EXISTS idx_opp_sources_crawl ON opportunity_sources(crawl_id,source_kind,document_type);
            CREATE INDEX IF NOT EXISTS idx_opp_sources_url ON opportunity_sources(crawl_id,source_url);
            CREATE TABLE IF NOT EXISTS opportunity_evidence (
              id INTEGER PRIMARY KEY AUTOINCREMENT,opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
              source_id INTEGER NOT NULL REFERENCES opportunity_sources(id) ON DELETE CASCADE,field_name TEXT NOT NULL,evidence_text TEXT NOT NULL,
              matched_keywords_json TEXT NOT NULL DEFAULT '[]',rule_ids_json TEXT NOT NULL DEFAULT '[]',content_id INTEGER REFERENCES content_items(id) ON DELETE SET NULL,
              document_content_id INTEGER REFERENCES document_content(id) ON DELETE SET NULL,source_location TEXT,evidence_hash TEXT NOT NULL,created_at TEXT NOT NULL,
              UNIQUE(opportunity_id,source_id,field_name,evidence_hash)
            );
            CREATE INDEX IF NOT EXISTS idx_opp_evidence_opp ON opportunity_evidence(opportunity_id,id);
            CREATE TABLE IF NOT EXISTS opportunity_status_history (
              id INTEGER PRIMARY KEY AUTOINCREMENT,opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
              previous_status TEXT,status TEXT NOT NULL,evidence TEXT NOT NULL,run_id INTEGER REFERENCES opportunity_extraction_runs(id),changed_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_opp_status_history ON opportunity_status_history(opportunity_id,id);
            CREATE TABLE IF NOT EXISTS opportunity_discovery_inputs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              source_kind TEXT NOT NULL,source_key TEXT NOT NULL,fingerprint TEXT NOT NULL,last_run_id INTEGER REFERENCES opportunity_extraction_runs(id),
              processed_at TEXT NOT NULL,UNIQUE(crawl_id,source_kind,source_key)
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS opportunity_search USING fts5(opportunity_id UNINDEXED,crawl_id UNINDEXED,category UNINDEXED,status UNINDEXED,title,body,organisation,tokenize='unicode61');
            CREATE TABLE IF NOT EXISTS graph_generation_runs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              status TEXT NOT NULL,started_at TEXT NOT NULL,finished_at TEXT,node_count INTEGER NOT NULL DEFAULT 0,
              edge_count INTEGER NOT NULL DEFAULT 0,error TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_graph_runs_crawl ON graph_generation_runs(crawl_id,id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_graph_active_run ON graph_generation_runs(crawl_id) WHERE status='running';
            CREATE TABLE IF NOT EXISTS graph_nodes (
              id TEXT PRIMARY KEY,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,node_type TEXT NOT NULL,
              label TEXT NOT NULL,source_url TEXT,parent_id TEXT REFERENCES graph_nodes(id) ON DELETE CASCADE,
              related_entity_id TEXT,description TEXT,content_ref_type TEXT,content_ref_id TEXT,status TEXT,
              metadata_json TEXT NOT NULL DEFAULT '{}',updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_graph_nodes_crawl_type ON graph_nodes(crawl_id,node_type,id);
            CREATE INDEX IF NOT EXISTS idx_graph_nodes_parent ON graph_nodes(crawl_id,parent_id);
            CREATE INDEX IF NOT EXISTS idx_graph_nodes_related ON graph_nodes(crawl_id,related_entity_id);
            CREATE INDEX IF NOT EXISTS idx_graph_nodes_url ON graph_nodes(crawl_id,source_url);
            CREATE TABLE IF NOT EXISTS graph_edges (
              id INTEGER PRIMARY KEY AUTOINCREMENT,crawl_id TEXT NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
              source_node_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
              target_node_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,edge_type TEXT NOT NULL,
              origin_type TEXT NOT NULL,origin_id TEXT NOT NULL,relationship_method TEXT NOT NULL,
              source_url TEXT,explanation TEXT NOT NULL,created_at TEXT NOT NULL,
              UNIQUE(crawl_id,source_node_id,target_node_id,edge_type,origin_type,origin_id)
            );
            CREATE INDEX IF NOT EXISTS idx_graph_edges_crawl_type ON graph_edges(crawl_id,edge_type,id);
            CREATE INDEX IF NOT EXISTS idx_graph_edges_source ON graph_edges(crawl_id,source_node_id);
            CREATE INDEX IF NOT EXISTS idx_graph_edges_target ON graph_edges(crawl_id,target_node_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS graph_node_search USING fts5(node_id UNINDEXED,crawl_id UNINDEXED,node_type UNINDEXED,label,body,tokenize='unicode61');
            ''')
            columns={row['name'] for row in db.execute('PRAGMA table_info(pages)').fetchall()}
            if 'redirect_url' not in columns:db.execute('ALTER TABLE pages ADD COLUMN redirect_url TEXT')
            opportunity_columns={row['name'] for row in db.execute('PRAGMA table_info(opportunities)').fetchall()}
            if 'funding_amount_max_value' not in opportunity_columns:db.execute('ALTER TABLE opportunities ADD COLUMN funding_amount_max_value REAL')
            if 'funding_amount_range_original' not in opportunity_columns:db.execute('ALTER TABLE opportunities ADD COLUMN funding_amount_range_original TEXT')
            crawl_columns={row['name'] for row in db.execute('PRAGMA table_info(crawls)').fetchall()}
            if 'owner_user_id' not in crawl_columns:db.execute('ALTER TABLE crawls ADD COLUMN owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL')
            db.execute('CREATE INDEX IF NOT EXISTS idx_crawls_owner ON crawls(owner_user_id,created_at)')
            user_columns={row['name'] for row in db.execute('PRAGMA table_info(users)').fetchall()}
            if 'google_sub' not in user_columns:db.execute('ALTER TABLE users ADD COLUMN google_sub TEXT')
            if 'name' not in user_columns:db.execute('ALTER TABLE users ADD COLUMN name TEXT')
            if 'avatar_url' not in user_columns:db.execute('ALTER TABLE users ADD COLUMN avatar_url TEXT')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google_sub ON users(google_sub) WHERE google_sub IS NOT NULL')
            db.execute('INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES(8,?)',(timestamp(),))
            if 'worker_pid' not in crawl_columns:db.execute('ALTER TABLE crawls ADD COLUMN worker_pid INTEGER')
            for col in ('extracted_count','tables_discovered','interactive_discovered','embedded_discovered'):
                if col not in crawl_columns:db.execute(f'ALTER TABLE crawls ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0')
            page_columns={row['name'] for row in db.execute('PRAGMA table_info(pages)').fetchall()}
            if 'extracted_at' not in page_columns:db.execute('ALTER TABLE pages ADD COLUMN extracted_at TEXT')
            document_columns={row['name'] for row in db.execute('PRAGMA table_info(documents)').fetchall()}
            additions={'sha256':'TEXT','storage_path':'TEXT','extraction_status':'TEXT NOT NULL DEFAULT "discovered"','mime_type':'TEXT','downloaded_at':'TEXT','extraction_method':'TEXT','error_message':'TEXT'}
            for col,definition in additions.items():
                if col not in document_columns:db.execute(f'ALTER TABLE documents ADD COLUMN {col} {definition}')
            if 'duplicate_of_id' not in document_columns:db.execute('ALTER TABLE documents ADD COLUMN duplicate_of_id INTEGER REFERENCES documents(id)')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_hash ON documents(crawl_id,sha256) WHERE sha256 IS NOT NULL')

    def create_crawl(self, crawl_id: str, url: str, domain: str, options: dict[str, Any], owner_user_id=None):
        now = timestamp()
        with self.connect() as db:
            db.execute('INSERT INTO crawls(id,start_url,domain,options_json,status,created_at,updated_at,owner_user_id) VALUES(?,?,?,?,?,?,?,?)', (crawl_id,url,domain,json.dumps(options),'queued',now,now,owner_user_id))
            db.execute('INSERT OR IGNORE INTO pages(crawl_id,url,depth,parent_url,discovered_at,state) VALUES(?,?,0,NULL,?,?)', (crawl_id,url,now,'queued'))
            self.activity(db,crawl_id,'info','Crawl queued.',url)

    @staticmethod
    def activity(db, crawl_id, kind, message, url=None):
        db.execute('INSERT INTO crawl_activity(crawl_id,kind,message,url,created_at) VALUES(?,?,?,?,?)',(crawl_id,kind,message,url,timestamp()))

    def get_crawl(self,crawl_id):
        with self.connect() as db:
            row=db.execute('SELECT * FROM crawls WHERE id=?',(crawl_id,)).fetchone()
            if not row:return None
            data=dict(row);data['options']=json.loads(data.pop('options_json'))
            data['activity']=[dict(r) for r in db.execute('SELECT * FROM crawl_activity WHERE crawl_id=? ORDER BY id DESC LIMIT 100',(crawl_id,)).fetchall()][::-1]
            data['stage_counts']={r['state']:r['n'] for r in db.execute('SELECT state,COUNT(*) n FROM pages WHERE crawl_id=? GROUP BY state',(crawl_id,)).fetchall()}
            data['extracted_pages']=db.execute('SELECT COUNT(*) FROM pages WHERE crawl_id=? AND extracted_at IS NOT NULL',(crawl_id,)).fetchone()[0]
            return data

    def upsert_google_user(self, email: str, google_sub: str, name: str, avatar_url: Optional[str] = None) -> dict[str, Any]:
        now = timestamp()
        with self.connect() as db:
            row = db.execute('SELECT id,email,name,avatar_url,google_sub,created_at FROM users WHERE google_sub=? OR email=?', (google_sub, email)).fetchone()
            if row:
                db.execute('UPDATE users SET email=?,google_sub=?,name=?,avatar_url=? WHERE id=?', (email, google_sub, name, avatar_url, row['id']))
                updated = db.execute('SELECT id,email,name,avatar_url,created_at FROM users WHERE id=?', (row['id'],)).fetchone()
                return dict(updated)
            cur = db.execute('INSERT INTO users(email,password_hash,created_at,google_sub,name,avatar_url) VALUES(?,?,?,?,?,?)', (email, 'oauth:google', now, google_sub, name, avatar_url))
            created = db.execute('SELECT id,email,name,avatar_url,created_at FROM users WHERE id=?', (cur.lastrowid,)).fetchone()
            return dict(created)

    def get_user(self, user_id: int) -> Optional[dict[str, Any]]:
        with self.connect() as db:
            row = db.execute('SELECT id,email,name,avatar_url,created_at FROM users WHERE id=?', (user_id,)).fetchone()
            return dict(row) if row else None

    def recent_crawls(self, limit=100, owner_user_id=None):
        with self.connect() as db:
            if owner_user_id is not None:
                ids=[r['id'] for r in db.execute('SELECT id FROM crawls WHERE owner_user_id=? ORDER BY created_at DESC LIMIT ?',(owner_user_id,limit)).fetchall()]
            else:
                ids=[r['id'] for r in db.execute('SELECT id FROM crawls ORDER BY created_at DESC LIMIT ?',(limit,)).fetchall()]
        return [self.get_crawl(crawl_id) for crawl_id in ids]

    def pages(self,crawl_id,limit=1000,offset=0):
        with self.connect() as db:
            rows=db.execute('SELECT p.*,x.meta_json AS extracted_meta,x.method AS extraction_method FROM pages p LEFT JOIN extracted_pages x ON x.page_id=p.id WHERE p.crawl_id=? ORDER BY p.id LIMIT ? OFFSET ?',(crawl_id,limit,offset)).fetchall()
            output=[]
            for row in rows:
                item=dict(row);meta=item.pop('extracted_meta',None)
                item['meta']=json.loads(meta) if meta else None;output.append(item)
            return output
    def documents(self,crawl_id,limit=1000,offset=0):
        with self.connect() as db:return [dict(r) for r in db.execute('SELECT d.*,m.title,m.author,m.creation_date,m.page_count,m.sheet_count,m.slide_count,m.metadata_json FROM documents d LEFT JOIN document_metadata m ON m.document_id=d.id WHERE d.crawl_id=? ORDER BY d.id LIMIT ? OFFSET ?',(crawl_id,limit,offset)).fetchall()]

    @staticmethod
    def decode_content(row):
        if row is None:return None
        data=dict(row)
        if data.get('data_json'):
            try:data['data']=json.loads(data.pop('data_json'))
            except json.JSONDecodeError:data['data']=None
        else:data['data']=None
        data.pop('data_json',None)
        page_meta=data.pop('page_meta_json',None)
        data['page_meta']=json.loads(page_meta) if page_meta else None
        return data

    def content(self,crawl_id,limit=100,offset=0,content_type=None,page_id=None):
        sql='SELECT c.*,p.url AS page_url,p.title AS page_title,p.parent_url AS page_parent_url,x.meta_json AS page_meta_json FROM content_items c JOIN pages p ON p.id=c.page_id LEFT JOIN extracted_pages x ON x.page_id=p.id WHERE c.crawl_id=?'
        params=[crawl_id]
        if content_type:sql+=' AND c.content_type=?';params.append(content_type)
        if page_id is not None:sql+=' AND c.page_id=?';params.append(page_id)
        sql+=' ORDER BY c.id LIMIT ? OFFSET ?';params.extend([limit,offset])
        with self.connect() as db:return [self.decode_content(r) for r in db.execute(sql,params).fetchall()]

    def content_item(self,crawl_id,content_id):
        with self.connect() as db:
            return self.decode_content(db.execute('SELECT c.*,p.url AS page_url,p.title AS page_title,p.parent_url AS page_parent_url,x.meta_json AS page_meta_json FROM content_items c JOIN pages p ON p.id=c.page_id LEFT JOIN extracted_pages x ON x.page_id=p.id WHERE c.crawl_id=? AND c.id=?',(crawl_id,content_id)).fetchone())

    def extraction_status(self,crawl_id):
        with self.connect() as db:
            crawl=db.execute('SELECT status,extracted_count,tables_discovered,interactive_discovered,embedded_discovered FROM crawls WHERE id=?',(crawl_id,)).fetchone()
            pages=db.execute('SELECT COUNT(*) total,SUM(CASE WHEN extracted_at IS NOT NULL THEN 1 ELSE 0 END) extracted FROM pages WHERE crawl_id=? AND content_type LIKE "%html%"',(crawl_id,)).fetchone()
            types={r['content_type']:r['n'] for r in db.execute('SELECT content_type,COUNT(*) n FROM content_items WHERE crawl_id=? GROUP BY content_type',(crawl_id,)).fetchall()}
            return {'status':crawl['status'],'pages_total':pages['total'] or 0,'pages_extracted':pages['extracted'] or 0,'items_total':crawl['extracted_count'],'tables':crawl['tables_discovered'],'interactive_sections':crawl['interactive_discovered'],'embedded_resources':crawl['embedded_discovered'],'types':types}

    def search_content(self,crawl_id,query,limit=50,offset=0):
        terms=[term for term in __import__('re').findall(r'[\w@.+-]+',query) if term]
        if not terms:return []
        match=' AND '.join('"'+term.replace('"','""')+'"*' for term in terms)
        with self.connect() as db:
            rows=db.execute('SELECT c.*,p.url AS page_url,p.title AS page_title,p.parent_url AS page_parent_url,bm25(content_search) rank FROM content_search s JOIN content_items c ON c.id=CAST(s.content_id AS INTEGER) JOIN pages p ON p.id=c.page_id WHERE content_search MATCH ? AND s.crawl_id=? ORDER BY rank LIMIT ? OFFSET ?',(match,crawl_id,limit,offset)).fetchall()
            return [self.decode_content(r) for r in rows]
