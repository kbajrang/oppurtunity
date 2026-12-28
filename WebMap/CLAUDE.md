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

## Accounts and production

Local auth can be enabled with `WEBMAP_AUTH_REQUIRED=true`. Production must set `WEBMAP_ENV=production`, `WEBMAP_AUTH_REQUIRED=true`, a unique `WEBMAP_AUTH_SECRET` of at least 32 characters, `WEBMAP_COOKIE_SECURE=true`, `WEBMAP_COOKIE_SAMESITE=none` for a separate Vercel origin, and an exact `WEBMAP_CORS_ORIGINS` value. Keep production SQLite and document files on persistent storage and back them up together. The current architecture is single-instance SQLite; do not scale it across backend instances or claim PostgreSQL support.

See `DEPLOYMENT.md` for container, backup, Vercel and backend host steps and limitations.
