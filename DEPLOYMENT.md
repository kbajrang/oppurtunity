# Running and deploying WebMap

## Recommended: run it on your own computer (free, private)

```sh
git clone <repository-url>
cd <repository-folder>
docker compose up -d --build
```

Open `http://localhost:8080`. Data is kept in the `webmap-data` Docker volume. The app only listens on `127.0.0.1`, so nobody else on your network can reach it. Keep the volume when stopping: use `docker compose down`, not `docker compose down -v` (that erases your data).

Update after pulling new code with `docker compose up -d --build`.

## Hosting it online for free

WebMap needs an always-on backend with a persistent disk, a headless browser and Tesseract, which most free web hosts (512 MB RAM, sleeping, no disk) cannot provide. Options:

- **Hugging Face Spaces (Docker SDK, free CPU basic: 2 vCPU, 16 GB RAM)** + **Vercel (free frontend):** push to `main` with the `HF_TOKEN` GitHub Actions secret configured to auto-deploy the Docker backend (`Dockerfile`) to `https://<hf-username>-webmap-backend.hf.space`, and set `VITE_API_BASE_URL` on Vercel to `https://<hf-username>-webmap-backend.hf.space/api`.
- **Oracle Cloud Always Free VM** (ARM, up to 24 GB RAM, persistent disk): install Docker, clone the repository and run the same `docker compose` command. Put it behind a login or VPN (see below).
- **Your own computer or a spare machine**, optionally exposed with a private tunnel such as Tailscale, for personal remote access.

Frontend-only hosts (Vercel, Netlify, GitHub Pages) can serve the built UI, but it still needs a reachable backend; set `VITE_API_BASE_URL` to the backend origin plus `/api` and `WEBMAP_CORS_ORIGINS` to the frontend origin.

## Privacy warning

There is no login. Every visitor to a hosted instance sees every crawl, document and result stored on it, and can start crawls. Do not host a public instance with private data. Add authentication (for example an Nginx basic-auth or an identity-aware proxy) before exposing it to the internet.

## Configuration

See `.env.example`. Main variables: `WEBMAP_DB_PATH`, `WEBMAP_DOCUMENT_STORAGE`, `WEBMAP_CORS_ORIGINS`, `WEBMAP_REQUEST_DELAY`, `WEBMAP_CONCURRENT_REQUESTS`, `WEBMAP_REQUEST_TIMEOUT`, `WEBMAP_MAX_DOWNLOAD_BYTES`, `WEBMAP_MAX_RETRIES`.

## Backups

Back up `/data/webmap.sqlite3` and `/data/document_storage` together. Stop the backend before copying the SQLite files.

## Limits

- SQLite means one backend instance only.
- Documents are stored on local disk; there is no object-storage adapter.
- Graph and discovery run as in-process background tasks.

## Local development

Frontend: `npm run dev`. Backend: `uvicorn backend.app.main:app --reload --port 8000`. Tests: `.venv/bin/python -m unittest discover -s backend/tests -v`. Frontend check: `npm run build`.
