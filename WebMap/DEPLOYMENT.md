# WebMap deployment guide

## Run locally in containers

```sh
docker compose up --build
```

Open `http://localhost:8080`. No login is required. SQLite and managed documents persist in the `webmap-data` named volume. Keep the volume when stopping services. Avoid `docker compose down -v` unless you intend to erase local data.

## Frontend on Vercel

Set the project root to `WebMap`, build command to `npm run build`, output directory to `dist`, and `VITE_API_BASE_URL` to the backend public origin plus `/api`. The `vercel.json` rewrite supports client-side routes. Do not put backend secrets in frontend variables.

## Backend hosting

Run the backend container as one always-running service with persistent storage mounted at `/data`. Configure:

- `WEBMAP_ENV=production`
- `WEBMAP_DB_PATH=/data/webmap.sqlite3`
- `WEBMAP_DOCUMENT_STORAGE=/data/document_storage`
- `WEBMAP_CORS_ORIGINS=https://<exact-vercel-origin>`
- `PORT=8000` if required by the hosting provider

No account, password, session secret, or cookie variables are needed. `GET /api/health` is the health check. This version has no authentication: all visitors can access the same shared workspace and its crawls, documents, opportunities, and research projects. Do not put private or sensitive material in this deployment.

## Data backups

Back up `/data/webmap.sqlite3` and `/data/document_storage` together. Stop the backend before copying SQLite files, or use SQLite’s online backup API. Test restoration in a separate environment.

## Known production limits

- SQLite is single-instance only; keep one backend replica.
- Document storage is local to the persistent volume; no S3 adapter is included.
- Crawl subprocesses persist on the mounted disk, while graph and opportunity discovery use in-process background tasks.
- The shared workspace is public and has no per-user access control.
- Combined maps use source-backed per-crawl relationships and do not infer cross-site links.

## Local checks

Run the frontend with `npm run dev` and the backend with `uvicorn backend.app.main:app --reload --port 8000`. Run backend tests with `.venv/bin/python -m unittest discover -s backend/tests -v`, and the frontend production build with `npm run build`.
