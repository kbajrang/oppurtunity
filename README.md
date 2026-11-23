# Opportunity Scout

Local-first, AI-assisted discovery of grants, fellowships, jobs, CSR and collaboration leads hidden deep inside
organisation websites (India focus: IKS, indigenous communities, environment, research).

**Status: M0 + M1 done** (project scaffold and the website crawler). LLM extraction arrives in M3.

## What M1 does
Give it a URL; it explores the site best-first and records *every* URL it meets with what happened to it.

- Respects robots.txt (RFC 9309 semantics, wildcard support via Protego, honours `Crawl-delay`), per-host rate limits
  that back off automatically on 429/503, retries with back-off, size caps, timeouts.
- Seeds from `sitemap.xml` (sitemap indexes, gzip, hardened XML parser) as well as links.
- Priority frontier: URL/anchor/context keyword scoring + a baseline so unknown sections still get explored.
  Pagination (`rel=next`, "Next", `?page=N`) is boosted. Embedding-based scoring plugs in at M3.
- Loop/trap protection: URL normalisation (tracking params, fragments, session ids), per-URL-shape caps
  (calendars, archives, pagination), repeated-segment and depth traps, depth/page/time budgets.
- Duplicate detection: normalised URLs, redirect targets, and identical page content.
- Documents (PDF/DOCX/XLS...) and external application links (Google Forms etc.) are **recorded, not downloaded**
  (downloading + text extraction is M2). PDFs hosted on other domains are kept too.
- JS-rendered pages: static fetch first; if the page looks like an empty JS shell, falls back to Playwright.
- Audit trail in Postgres: `pages` (state, skip reason, depth, discovered-from, hash, text), `crawl_runs`, `crawl_log`.
  Re-crawling the same site reuses page rows and flags changed content (`changed`).

Never crawled: other domains, login/admin/feed paths, robots-disallowed paths, assets (images/CSS/JS).
If robots.txt returns a 5xx or is unreachable, the site is treated as fully disallowed (per RFC 9309).

## Setup
```bash
# 1. database (Postgres 16 + pgvector)
docker compose up -d

# 2. backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt        # add requirements-js.txt for the Playwright fallback
cp ../.env.example .env                    # set OPPS_CONTACT to your email
# optional, for JS-rendered sites:
pip install -r requirements-js.txt && playwright install chromium

# 3. test
pytest

# 4. crawl (CLI)
python -m app.cli crawl https://example.org --max-pages 100 --max-depth 4
#    add --db sqlite:///scout.sqlite to skip Postgres while experimenting

# 5. or run the API
uvicorn app.main:app --reload
#   POST /crawls {"url": "https://example.org"}   -> {"run_id": 1}
#   GET  /crawls/1            live progress + stats + skip reasons
#   GET  /crawls/1/pages?state=skipped&skip_reason=robots_disallowed
#   GET  /crawls/1/pages?kind=document
#   GET  /crawls/1/log
```

## Layout
```
backend/app/
  config.py    settings (env prefix OPPS_)       urls.py      normalise, scope, traps, link kinds
  models.py    SQLAlchemy tables                 scoring.py   link prioritisation
  engine.py    crawl loop, budgets, persistence  extract.py   HTML -> text/links, JS-shell detection
  fetcher.py   httpx + Playwright fallback       robots.py    robots.txt cache
  sitemap.py   sitemap discovery                 service.py / cli.py / main.py   entry points
backend/tests/ unit tests + a local fake site (robots, sitemap, traps, duplicates, PDFs, 404s)
```

## Roadmap
M2 document extraction -> M3 LLM triage/extraction/validation -> M4 dedup + scoring -> M5 API + dashboard ->
M6 real-site testing -> M7 org intelligence + leads -> M8 OCR, incremental recrawl, scheduling.
