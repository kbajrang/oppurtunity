# WebMap

WebMap is a local-first website discovery and content research workspace. Phase 1 established the responsive dashboard. Phase 2 added crawl configuration. Phase 3 added a real Scrapy crawler and SQLite resource index. Phase 4 extracts structured HTML content. Phase 5 extracts supported linked files. Phase 6 adds deterministic evidence-backed opportunity discovery. Phase 7 adds interactive, source-traceable website maps.

## What is WebMap?

WebMap (Opportunity Scout) turns a website into a searchable, evidence-backed knowledge base. Give it a URL and it crawls the site, extracts the text, tables, accordions/tabs and linked documents (PDF, Word, Excel, PowerPoint, CSV, scanned PDFs via OCR), then detects **opportunities** such as funding calls, grants, fellowships, internships, vacancies, tenders/RFPs, training programmes and CSR schemes. It also draws an interactive map of how the pages, documents and findings connect.

Everything is deterministic and traceable: no AI or paid APIs are used. Every detected opportunity links back to the exact page, document page, sheet row or slide it came from, with the matched keywords and rule IDs that explain why it was flagged.

### Who it is for

- **NGOs, researchers and students** who track grants, fellowships, internships and calls for proposals across many institutional websites.
- **Consultants and vendors** who watch for tenders and RFPs.
- **Job seekers** who monitor careers and vacancy pages.
- **Analysts and journalists** who need to search and cite the contents of large sites and their PDFs.

### How it works

1. **Explore website:** enter a URL and set depth, page limit, document handling, OCR and domain scope. The crawler respects `robots.txt` and applies a request delay.
2. **Extract:** pages and documents are parsed into structured, searchable content (SQLite FTS5).
3. **Discover opportunities:** rules scan the stored content (no recrawl) and produce opportunities with category, organisation, amount, deadline, status (Open / Upcoming / Closed / Historical / Needs verification), confidence (0-100) and source evidence.
4. **Explore the results:** filter, search, compare, map and export them.

### Main screens

| Screen | What you can do |
| --- | --- |
| Overview | Dashboard of crawls and totals |
| Explore website | Start, pause, resume or cancel a crawl; browse extracted content |
| Website maps | Interactive graph (hierarchy, relationships, opportunities) with search and source links |
| Research workspace | Group several websites into a project, compare opportunities, list organisations, export PDF, DOCX or CSV reports |
| Discover opportunities | Run or re-run detection per website; filter by category, status, deadline, funding, organisation, geography and file type; view evidence |
| Extracted documents | Browse and search the text of downloaded files |
| Search everything | One search across pages, documents and opportunities |

### Typical uses

- Find every open funding call, tender or vacancy on a site, including those buried in PDFs.
- Track a list of institutions in one research project and compare their programmes side by side.
- Check *why* something was flagged and open the original source to verify it.
- Export a sourced report for sharing.

### Quick start (Docker)

```sh
docker compose up -d --build
```

Open `http://localhost:8080`, choose **Explore website**, enter a URL (for example `https://example.org/`) and start the crawl. When it completes, open **Discover opportunities**, select the website and click **Run discovery**.

### Troubleshooting

- **Site shows 0 pages / 0 opportunities:** the crawl may not have finished, or the containers are running an old image. After pulling or editing code, rebuild with `docker compose up -d --build`.
- **Crawl ends as "failed" with pages still queued:** older versions queued images and other non-HTML files as pages. This is fixed in the crawler, which now skips static assets. Start a new crawl.
- Results reflect only successfully extracted content. Treat detections as leads to verify, not guarantees.

## Run locally

Requirements: Node.js/npm and Python 3.9+.

Terminal 1 — backend:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m playwright install chromium
# Optional, required only to OCR scanned PDF pages:
brew install tesseract
uvicorn backend.app.main:app --reload --port 8000
```

Terminal 2 — frontend:

```sh
npm install
npm run dev
```

The Vite server proxies `/api` to `127.0.0.1:8000`. API docs are available at `http://127.0.0.1:8000/docs`.

## Phase 4 extraction

Successful HTML pages are parsed deterministically. The engine stores metadata, heading ancestry, text blocks, lists, tables with row/cell relationships and links, details/ARIA accordions, tabs/panels, nested navigation, select options, contacts, dates, public addresses, highlighted text, and embedded iframe references. Each content item carries its source page, section, extraction method/time, DOM id/selector when available, and an original link or real source fragment when available.

Playwright runs only on pages whose static markup indicates an app shell with little text or empty interactive panels. It expands semantic `details`, selects ARIA tabs, and opens safe disclosure controls within configured limits. It does not submit forms. Failed browser rendering is logged and the static extraction is retained.

Open **Content Explorer** from a crawl workspace to browse pages, headings, tables, accordions, tabs, and extracted text. Search matches across headings, paragraphs, lists, table text, and interactive content use SQLite FTS5 and retain source references.

Document downloads are bounded by each crawl's maximum file size and stored in a managed local folder using content hashes. PDF, XLSX, XLS, CSV, DOCX, PPTX, TXT, and HTML files are processed deterministically. Legacy DOC/PPT and macro-enabled formats are reported as unsupported and never executed. PDF pages, paragraphs, spreadsheet rows/sheets, and presentation slides keep their original locations. OCR runs only on image-only PDF pages when enabled. `pytesseract` also requires the Tesseract executable and English data installed separately; Telugu and Hindi language data can be configured when available.

Open **Documents Explorer** from the crawl workspace or sidebar to review files and search their extracted contents across the selected crawl. Search filters include file format, and results retain document URL and page, sheet/row, or slide location.

## API

Crawler endpoints: `/api/crawls`, `/api/crawls/{id}`, `/pause`, `/resume`, `/cancel`, `/pages`, `/documents`, and `/api/health`.

Document endpoints include `/api/documents/{id}`, `/content`, `/pages`, `/tables`, `/download`, plus `/api/crawls/{id}/document-extraction-status` and `/api/crawls/{id}/documents/search?q=terms&file_type=pdf`.

Content endpoints:

- `GET /api/crawls/{id}/content`
- `GET /api/crawls/{id}/content/{content_id}`
- `GET /api/crawls/{id}/tables`
- `GET /api/crawls/{id}/sections`
- `GET /api/crawls/{id}/extraction-status`
- `GET /api/crawls/{id}/page/{page_id}/content`
- `GET /api/crawls/{id}/search?q=terms`

SQLite defaults to `backend/webmap.sqlite3` (override with `WEBMAP_DB_PATH`). Schema, crawler behavior, safety limits, and API details are in [backend/README.md](backend/README.md).

## Tests

```sh
npm run build
.venv/bin/python -m unittest discover -s backend/tests -v
```

Controlled fixtures cover crawler resources, robots/sitemaps, valid PDF/XLSX download and extraction, duplicates and corrupt files, real Tesseract OCR page/confidence persistence, DOCX, PPTX, source relationships, SQLite/FTS search, and JavaScript-rendered tabs/accordions. Install Tesseract for the OCR fixture and real scans. The crawler fixture test opens a localhost listener. Playwright tests require Chromium from `python -m playwright install chromium`.

## Phase boundary

The crawler discovers resources and Phases 4–5 extract HTML and supported document content. PDF tables rely on PyMuPDF's deterministic table finder and may miss borderless or visually irregular layouts. Legacy binary DOC/PPT and macro-enabled Office files remain unsupported. Scanned-page OCR depends on a separately installed Tesseract executable and language data. No AI or external AI API is used.

## Phase 6 — Opportunity discovery

Discover Opportunities runs as a separate, rerunnable processing stage over the stored Phase 4 HTML content and Phase 5 document content. It does not recrawl the website. The engine groups extracted records by page section, PDF page/document heading, slide, or spreadsheet sheet and row. It uses local JSON keyword/rule registries, normalized phrase matches, contextual application language, eligibility/amount/deadline cues, and deterministic confidence/completeness scoring. It uses no AI, language models, embeddings, or paid services.

Detected items retain exact evidence, matched terms, rule IDs, section headings, content IDs, source webpage/document URLs, and page/sheet/row/slide locations. Duplicate title/category/programme matches within a crawl share one opportunity while retaining source and evidence records. Historical records are kept distinct from current ones. A future deadline alone never sets Open; explicit current invitation/status wording is required. Range amounts retain both endpoints when parsed. Search uses SQLite FTS5; filters use normal SQL over stored fields.

`GET /api/crawls` supplies the real crawl list for the opportunity workspace. Run discovery with `POST /api/crawls/{crawl_id}/discover-opportunities` and optional `{"force_reprocess": true}`. Poll `GET /api/crawls/{crawl_id}/opportunity-discovery-status`. Browse results at `GET /api/crawls/{crawl_id}/opportunities`; use `GET /api/opportunities/search?q=...` for FTS5 search. Additional APIs provide opportunity detail, evidence, sources, categories and real statistics:

- `GET /api/opportunities/{opportunity_id}`
- `GET /api/opportunities/{opportunity_id}/evidence`
- `GET /api/opportunities/{opportunity_id}/sources`
- `GET /api/opportunities/categories`
- `GET /api/opportunities/statistics`

Result listing and search support category, organisation, status, deadline range, normalized funding range, source website, geographic coverage and document type filters, with pagination and sorting.

The database adds `opportunities`, `opportunity_sources`, `opportunity_evidence`, `opportunity_categories`, `opportunity_rules`, `opportunity_extraction_runs`, `opportunity_status_history`, `opportunity_discovery_inputs`, and an `opportunity_search` FTS5 index. Prior extracted content is unchanged. Keyword and scoring configuration lives in `backend/app/discovery/keyword_registry.json` and `rule_registry.json`.

Scoring is a transparent weighted match strength from 0–100, not a probability. Amount parsing recognizes common INR/foreign currency forms and lakh/crore/million units; ambiguous number-only amounts are ignored. Dates are extracted only when tied to deadline/start cues, so publication dates are not used as deadlines. A phrase-based classifier can miss unusual wording or produce candidates that need human review; status remains Unknown/Needs verification when current availability is not established. Historical labeling relies on explicit archive/past-period language. Entity matching and duplicate grouping are deterministic and may require review for similarly named programmes. Search and results only reflect successfully extracted source records; they do not guarantee website completeness.

Focused discovery tests use controlled HTML, stored PDF-page fixtures, and an extracted spreadsheet row to verify funding, CSR, government subsidy, fellowship and training cases; false-positive suppression; date/amount parsing; historical, upcoming, closed and unknown status; FTS search; reruns; duplicate source retention; evidence traceability; and API filtering. Run all checks with:

```sh
.venv/bin/python -m unittest discover -s backend/tests -v
npm run build
```

The opportunity discovery engine remains in Phase 6; Phase 7 adds only the graph view of those stored records.

## Phase 7 — Interactive Website Intelligence Map

Website Maps builds a graph from records already saved for one crawl: the crawl root and page hierarchy, extracted headings/interactive sections/tables/navigation, linked documents, PDF pages, workbook sheets, presentation slides, opportunities, organisations with stored provider evidence, and exact evidence records. Nodes refer to the original page, document, or content IDs; graph tables do not copy full page or document contents. An edge is created only from an existing parent URL, extracted href, document source page, stored opportunity source, or evidence foreign key. Each edge retains its source record ID, relationship method, source URL, and a plain-language explanation. No AI or speculative keyword-based links are used.

The SQLite schema adds `graph_generation_runs`, `graph_nodes`, `graph_edges`, and the `graph_node_search` FTS5 index. Node types are website, page, navigation, section, heading, table, document, PDF page, Excel sheet, presentation slide, opportunity, organisation, evidence, and external reference. Relationships include PARENT_OF, CONTAINS, LINKS_TO, ANNOUNCES, HAS_EVIDENCE, EXTRACTED_FROM, and PROVIDED_BY. A graph rebuild uses stable node IDs and replaces only the map snapshot; crawl, extraction, document, and opportunity history remains unchanged. Failed rebuild transactions preserve the previous graph.

Open **Website maps** from the sidebar to choose a real stored crawl. Build or rebuild its map, then use Hierarchy, Relationships, or Opportunities views. The graph starts with a bounded slice; node neighborhood requests lazily fetch connected records. SQLite FTS5 search, node/edge filters, fit/zoom/reset controls, a collapsible hierarchy, a details panel, original URLs, and links into Content Explorer, Documents Explorer, and Discover Opportunities are provided.

Graph endpoints:

- `POST /api/crawls/{crawl_id}/graph/rebuild`
- `GET /api/crawls/{crawl_id}/graph/status`
- `GET /api/crawls/{crawl_id}/graph?view=hierarchy|relationships|opportunities&limit=150`
- `GET /api/crawls/{crawl_id}/graph/nodes?q=terms&node_type=page&parent_id=...&limit=100&offset=0`
- `GET /api/crawls/{crawl_id}/graph/edges?edge_type=CONTAINS&node_id=...&limit=300&offset=0`
- `GET /api/crawls/{crawl_id}/graph/node/{node_id}`
- `GET /api/crawls/{crawl_id}/graph/neighborhood/{node_id}?depth=1&limit=200`
- `GET /api/crawls/{crawl_id}/graph/statistics`

Graph generation and search are covered by `backend/tests/test_graph.py`; the production UI is checked with `npm run build`. Current limits: the graph is per crawl (cross-website links are not generated); source items without a stored relational reference are not connected; initial slices and neighborhoods are capped; PDF tables and page/source extraction remain subject to existing Phase 5 limitations. The three modes use the same persisted graph and differ in their initial view.

## Phase 8 — Research workspace and deployment preparation

Phase 8 adds a shared multi-website research workspace, unified FTS5 search, cross-website opportunity lists, an organisation directory, opportunity comparison, report exports and a combined graph view. Research projects refer to existing crawl IDs and do not duplicate page, document or opportunity records. Organisation names come from stored opportunity records and are not enriched with unsupported organisation types or locations. The login system was removed at the operator’s request: all visitors share the same public workspace. Do not store private or sensitive material there.

The application has no login, registration, session cookies, or account isolation. The backend uses a shared internal workspace owner only to preserve existing research-project database relationships.

### Phase 8 API

- `GET /api/statistics`
- `GET /api/research/projects`, `POST /api/research/projects`, `PATCH /api/research/projects/{project_id}`, `DELETE /api/research/projects/{project_id}`
- `GET /api/research/projects/{project_id}/websites`
- `POST /api/research/projects/{project_id}/websites` — start a crawl and attach it
- `POST` and `DELETE /api/research/projects/{project_id}/websites/{crawl_id}` — link or unlink an existing crawl
- `GET /api/research/search?crawl_ids=...&q=...` — search HTML, document and opportunity FTS indexes
- `GET /api/research/opportunities?crawl_ids=...` — cross-website opportunity list with deterministic filters and sorting
- `GET /api/research/organisations?crawl_ids=...` — names and source-linked programmes recorded in discovered opportunities
- `POST /api/research/opportunities/compare` — compare 2–6 stored opportunity IDs
- `GET /api/research/graph?crawl_ids=...&view=...` — limited graph records from selected crawls; no speculative cross-site edges
- `GET /api/research/projects/{project_id}/export?format=pdf|docx` and `GET /api/research/projects/{project_id}/export.csv`

Research exports use stored values only, include source URLs, and label absent opportunity fields as not specified. Unified search filters include website, extracted content type, document type, opportunity category, status, organisation, geographic text and opportunity deadline dates.

`backend/tests/test_phase8.py` covers shared research projects, stored HTML FTS results with original source URLs, and PDF/DOCX/CSV export responses.

### Local Docker

From this directory, run:

```sh
docker compose up --build
```

Open `http://localhost:8080`. SQLite and managed documents persist in the `webmap-data` named volume. For a clean local stop, use `docker compose down`; avoid `docker compose down -v` unless you intend to erase the local database and document files.

### Privacy

WebMap stores everything (crawls, documents, results) in a local SQLite file and a local folder inside a Docker volume on your computer. Nothing is sent to any third party, and the Docker setup listens only on `127.0.0.1`, so other devices on your network cannot reach it. Anyone who can open the app sees all stored data, because there is no login. Keep it local, or add authentication before hosting it publicly. See [DEPLOYMENT.md](DEPLOYMENT.md).

### Limits

Production uses persistent SQLite and a single backend instance. Horizontal scaling, object storage, PostgreSQL and durable queues are not implemented. Crawl jobs run as local worker processes and need persistent storage.

## License

MIT. See [LICENSE](LICENSE).
