# WebMap contributor notes

WebMap is a deterministic website discovery application. Never add AI, LLM, embeddings, or external AI API calls.

## Project layout

- `src/` contains the React and TypeScript application.
- `src/features/` contains crawl, content, document, opportunity, map, search, and research screens.
- `backend/app/main.py` defines FastAPI routes and API integration.
- `backend/app/crawler/` contains Scrapy jobs and scheduling.
- `backend/app/services/` contains HTML and document processing.
- `backend/app/discovery/` contains deterministic opportunity rules.
- `backend/app/graph/` builds provenance-backed per-crawl graphs.
- `backend/app/database/store.py` owns the additive SQLite schema.

## Local checks

Run the frontend with `npm run dev` and the backend from this folder with `uvicorn backend.app.main:app --reload --port 8000`. Run backend checks with `.venv/bin/python -m unittest discover -s backend/tests -v`; fixture tests bind local ports. Run the production frontend check with `npm run build`.

Use additive database changes. Keep page, document, opportunity, graph, and evidence provenance intact. Do not add fabricated crawl or extraction results to production screens. Preserve user work already present in the Git worktree.

## Deployment

The application has no authentication; all visitors share one public workspace. Do not store sensitive material. Keep the production backend at one instance with SQLite and document storage on persistent storage. See `DEPLOYMENT.md` for run and backup instructions.
