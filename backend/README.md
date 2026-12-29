# WebMap crawler backend

## Setup (macOS)

From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
# Optional, needed only for scanned PDF OCR:
brew install tesseract
uvicorn backend.app.main:app --reload --port 8000
```

Health check: `http://127.0.0.1:8000/api/health`. Interactive API schema: `http://127.0.0.1:8000/docs`.

The React development server proxies `/api` to `127.0.0.1:8000`; run it in a second terminal with `npm run dev`.

## Crawl lifecycle

`POST /api/crawls` validates the request, creates a SQLite crawl record and seed URL, then starts a dedicated Scrapy worker process and returns HTTP 202. The worker observes robots.txt through Scrapy's robots middleware, reads sitemap declarations and sitemap indexes, crawls HTML links within the configured boundary, and downloads linked documents using the same site policy, request timeout, retry, and file-size limits. Downloads are signature-checked and stored under managed `document_storage` by SHA-256. Office packages are never executed; archive members and total decompressed size are checked before parsing. Duplicate file hashes share a processed copy within the crawl. Pause/resume use process signals; cancel terminates the worker. A restarted API marks orphaned running jobs paused; resume restarts from queued URLs persisted in SQLite.

Database defaults to `backend/webmap.sqlite3`. Override with `WEBMAP_DB_PATH`. Request delay defaults to one second and is configurable with `WEBMAP_REQUEST_DELAY`; concurrent requests default to four and are capped at eight. The descriptive user agent and request timeout are configurable in `backend/app/config.py`.

## Endpoints

- `GET /api/health`
- `POST /api/crawls`
- `GET /api/crawls/{crawl_id}`
- `POST /api/crawls/{crawl_id}/pause`
- `POST /api/crawls/{crawl_id}/resume`
- `POST /api/crawls/{crawl_id}/cancel`
- `GET /api/crawls/{crawl_id}/pages`
- `GET /api/crawls/{crawl_id}/documents`
- `GET /api/crawls/{crawl_id}/document-extraction-status`
- `GET /api/crawls/{crawl_id}/documents/search?q=grant&file_type=pdf`
- `GET /api/documents/{document_id}`
- `GET /api/documents/{document_id}/content?limit=100&offset=0`
- `GET /api/documents/{document_id}/pages`
- `GET /api/documents/{document_id}/tables`
- `GET /api/documents/{document_id}/download` (verified managed files only)

## Tests

```sh
.venv/bin/python -m unittest discover -s backend/tests -v
```

Tests use an in-process fixture website. The explicit `WEBMAP_TEST_ALLOW_PRIVATE_HOSTS=1` bypass is only used by that fixture test to permit localhost; do not set it for normal backend runs.

## Phase boundary and limitations

Private and reserved IP destinations are blocked by middleware as an initial SSRF defense; network egress policy should also be enforced by the deployment environment. Legacy `.doc`/`.ppt` and macro-enabled Office formats are recorded as unsupported. PyMuPDF table detection is heuristic and can miss borderless layouts. `.xls` formulas are not exposed by xlrd. Workbook processing is capped at 100,000 rows per sheet. OCR is optional and requires the Tesseract executable plus language data; English (`eng`) is selected by default and additional trained packs can be configured with `ocrLanguages`.

## HTML extraction (Phase 4)

Every successful HTML page is passed through `HtmlExtractor` after crawl metadata is saved. Extraction is deterministic and stores page metadata plus source-linked content records. Heading ancestry is represented by `parent_content_id`; content also keeps page URL, section heading, DOM id, selector, real fragment (only when the source provides an id), original link, extraction method, and timestamp. Tables retain captions, headers, row/cell boundaries, cell links, and nested table JSON.

Static extraction covers metadata, headings, breadcrumbs, paragraphs, lists, quotes, highlighted text, menu and inline links, email/phone/date/address candidates, tables, details/ARIA accordions, tabs and tab panels, select options, and iframe references. SQLite FTS5 indexes item text, including table and interactive-section content.

Playwright is called selectively for script-heavy app shells or empty dynamic tab/region panels, not for ordinary static pages. Browser actions are limited to `details`, ARIA tabs, and safe expanded-content controls; generic form-submit buttons are excluded. Images, media, and fonts are blocked, downloads are disabled, and public-host checks are applied to browser subrequests. Limits are sent with crawl options (`maxInteractionCount`, `maxPageLoadTime`, `dynamicWaitTime`, `maxPageBytes`). Install the browser once after installing requirements:

```sh
python -m playwright install chromium
```

Browser-launch failures are logged while the static HTML extraction is retained.

## Content APIs

- `GET /api/crawls/{crawl_id}/content?limit=100&offset=0&content_type=paragraph&page_id=1`
- `GET /api/crawls/{crawl_id}/content/{content_id}`
- `GET /api/crawls/{crawl_id}/tables`
- `GET /api/crawls/{crawl_id}/sections`
- `GET /api/crawls/{crawl_id}/extraction-status`
- `GET /api/crawls/{crawl_id}/page/{page_id}/content`
- `GET /api/crawls/{crawl_id}/search?q=grant`

## Document extraction (Phase 5)

`document_processor.py` verifies MIME/signature, enforces configured file and Office decompression limits, stores verified binaries under the configured managed directory (`WEBMAP_DOCUMENT_STORAGE`), and extracts deterministic structured records. SQLite stores file metadata separately from page text, content items, structured tables, workbook/sheet/row records, OCR page results, processing errors, and the `document_search` FTS5 index. Source URL, parent webpage, file hash, and exact page/sheet/row/slide location are retained. Unsupported legacy and macro-enabled formats are reported without being executed.

PDF text and links use PyMuPDF. `find_tables()` is used where available; visually complex tables may still need manual review. OCR runs selectively on image-only pages only when a crawl has `ocrEnabled=true`. DOCX uses python-docx, XLSX uses openpyxl, XLS uses xlrd, CSV uses pandas with standard-library encoding/dialect fallback, and PPTX uses python-pptx. `.ppt` and `.doc` are unsupported in this iteration. Speaker notes are read when python-pptx exposes them.

Files reside in `backend/document_storage` by default and are excluded from version control. Downloads are served only after resolving to that directory and verifying the stored SHA-256. Configure the crawl's `maxDocumentBytes` setting to bound individual downloads; the application default ceiling is 100 MB. Processing errors are persisted per document and do not terminate the crawl.

## Opportunity discovery (Phase 6)

`backend/app/discovery/` contains the deterministic classifier, configurable keyword and rule registries, evidence handling, amount/date/eligibility/application extractors, status rules, and incremental engine. It consumes `content_items` from extracted HTML pages and `document_content`/spreadsheet rows from processed files already in the crawl database. Discovery is separate from crawling and extraction; reruns reuse stored content and skip unchanged source groups unless `force_reprocess` is requested.

The engine preserves source records and evidence (including exact text, IDs, matched terms, rules, source URL, webpage parent, section, and document location) in SQLite. Matching is context-aware: a category keyword without application/call intent is not enough. Historical and explicit negative context suppress an Open label. A deadline by itself does not establish Open. Confidence is a weighted deterministic match score, not a probability; information completeness is reported separately. Duplicate announcements with the same normalized title/category and compatible organisation/application details merge into one record, while all source references remain attached. Rule and keyword registries are JSON files so terms can be extended without editing the core engine.

### Opportunity endpoints

- `POST /api/crawls/{crawl_id}/discover-opportunities` — starts a background discovery run; JSON body may include `force_reprocess`.
- `GET /api/crawls/{crawl_id}/opportunity-discovery-status`
- `GET /api/crawls/{crawl_id}/opportunities`
- `GET /api/opportunities/search?q=...` — SQLite FTS5 search.
- `GET /api/opportunities/{opportunity_id}`
- `GET /api/opportunities/{opportunity_id}/evidence`
- `GET /api/opportunities/{opportunity_id}/sources`
- `GET /api/opportunities/categories`
- `GET /api/opportunities/statistics`

List and search filters include category, organisation, status, deadline bounds, funding bounds, website, geography, and document type. Results are paginated; list sorting supports recent, deadline, confidence, and funding. Run status includes processed/skipped source counts, candidates, errors and stored opportunity counts.

The schema adds category/rule registries, extraction runs, opportunities, sources, evidence, status history, source fingerprints for incremental processing, and an FTS5 opportunity search index. Funding ranges preserve the original range and normalized minimum/maximum where detected. Existing Phase 3–5 rows remain intact.

### Deterministic discovery limits

Keyword phrases and regex patterns cannot understand every paraphrase or resolve all programme/entity ambiguity. Amounts require a currency/unit or explicit amount context and date expressions require deadline/start cues. A future deadline does not establish availability; an explicit current invitation can. Archived wording has precedence over stale closed/open phrases. Results with unclear availability remain Unknown or Needs verification. Manually verify source content before acting. Existing Phase 5 format and extraction limitations continue to apply (for example legacy DOC/PPT unsupported and heuristic PDF table detection).

The frontend entry is **Discover Opportunities** in the sidebar. It uses only stored database records, provides no sample opportunity rows or fabricated totals, and links each result to its original page/document (with PDF page fragments when available). Search runs through FTS5; filters use SQLite queries. A discovery retry does not trigger a website crawl.

Focused tests cover HTML grant/CSR/scheme/fellowship/training examples, a false-positive report, historical and upcoming/closed/unknown statuses, range amounts, page/sheet/row source locations, duplicate HTML/PDF announcements, FTS search, and API-level filtering. Run them with:

```sh
.venv/bin/python -m unittest backend.tests.test_opportunities -v
```

## Website intelligence graph (Phase 7)

`backend/app/graph/graph_builder.py` builds stable, deduplicated graph nodes from saved crawl pages, HTML content, discovered/processed documents, document pages/sheets/slides/tables, opportunities, and stored evidence. Graph edges are based only on persisted provenance: recorded parent pages, extracted links, document source pages, opportunity source rows, evidence content references, and organization evidence. Edge rows include `origin_type`, `origin_id`, `relationship_method`, `source_url`, and a human-readable relationship reason. Failed builds are rolled back without replacing the previous graph snapshot.

Tables: `graph_generation_runs`, `graph_nodes`, `graph_edges`, and FTS5 `graph_node_search`. The node content references point back to original records; full extracted page/document bodies are not duplicated. Graph generation is scoped to one crawl. It does not infer cross-site relationships.

Graph API:

- `POST /api/crawls/{crawl_id}/graph/rebuild` — queues a background rebuild.
- `GET /api/crawls/{crawl_id}/graph/status`
- `GET /api/crawls/{crawl_id}/graph?view=hierarchy|relationships|opportunities&limit=150`
- `GET /api/crawls/{crawl_id}/graph/nodes?q=...&node_type=...&parent_id=...&limit=100&offset=0`
- `GET /api/crawls/{crawl_id}/graph/edges?edge_type=...&node_id=...&limit=300&offset=0`
- `GET /api/crawls/{crawl_id}/graph/node/{node_id}`
- `GET /api/crawls/{crawl_id}/graph/neighborhood/{node_id}?depth=1&limit=200`
- `GET /api/crawls/{crawl_id}/graph/statistics`

The map reads node search from SQLite FTS5. Initial graphs and node neighborhoods have limits; clients should expand neighborhoods instead of loading the full graph. `backend/tests/test_graph.py` verifies real HTML/document/opportunity/evidence fixture relationships, provenance, all three views, filters, search, endpoint payloads, neighborhood loading, and repeatable rebuilds.
