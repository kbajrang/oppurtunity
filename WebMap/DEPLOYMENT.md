# WebMap deployment guide

## Current state

The Vite frontend and FastAPI backend have local Docker configuration. No cloud service has been created and no deployment URL exists. The backend currently uses SQLite and local managed document storage, so it must run as one backend instance on persistent storage. Production start-up fails unless auth, secure cookies, secret and CORS settings are configured.

## Run locally in containers

```sh
cp .env.example .env
docker compose up --build
```

Browse to `http://localhost:8080` and sign in with username `Admin` and password `Admin123`. These credentials are local Compose defaults; set `WEBMAP_ADMIN_USERNAME` and `WEBMAP_ADMIN_PASSWORD` in `.env` to override them. The `webmap-data` volume contains both SQLite and `document_storage`. Keep the volume when stopping services. Never put a production database or extracted files only in an ephemeral container layer.

## Frontend on Vercel

Import the existing Git repository, set the project root to `WebMap`, use `npm run build`, and set the output directory to `dist`. Set `VITE_API_BASE_URL` to the backend public origin followed by `/api`, for example `https://your-api-host.example/api`. The `vercel.json` rewrite sends client-side routes to `index.html`. Vite deployment details are in the [Vercel Vite guide](https://vercel.com/docs/frameworks/frontend/vite).

Use a Preview API and database for preview deployments. Do not put backend secrets in variables beginning with `VITE_`, since Vite embeds those values in browser assets.

## Backend hosting

The backend container needs one always-running service and a persistent mount at `/data`. Set these backend variables in the hosting provider, never in frontend build variables:

- `WEBMAP_ENV=production`
- `WEBMAP_AUTH_REQUIRED=true`
- `WEBMAP_ADMIN_USERNAME` and `WEBMAP_ADMIN_PASSWORD` set to a unique production account; the local default password is rejected
- `WEBMAP_AUTH_SECRET` to a randomly generated value at least 32 characters long
- `WEBMAP_DB_PATH=/data/webmap.sqlite3`
- `WEBMAP_DOCUMENT_STORAGE=/data/document_storage`
- `WEBMAP_COOKIE_SECURE=true`
- `WEBMAP_COOKIE_SAMESITE=none` when the frontend and API use different sites
- `WEBMAP_CORS_ORIGINS=https://<exact-vercel-origin>`

Use `GET /api/health` for the host health check. Keep the number of API instances at one while SQLite is used. Keep the document directory on the same persistent mount as the database. Render documents persistent disks as available on paid web services in its [disk documentation](https://render.com/docs/disks); Railway documents persistent volumes and per-GB billing in its [volume reference](https://docs.railway.com/volumes/reference). Provider capabilities and charges can change. Review the current provider billing page before creating a service. No service should be provisioned without the account holder’s approval.

### Railway Free setup used for this project

The Railway workspace is on its Free plan. This plan currently has one project per workspace and includes a shared usage-credit allowance, one 0.5 GB persistent volume, and serverless sleep when idle. If usage reaches the included credits, services stop until the next cycle; do not upgrade the workspace unless you approve the cost. The free limits and behavior are described in the [Railway Free plan documentation](https://docs.railway.com/pricing/free-plan).

The WebMap backend service should use GitHub branch `main`, root directory `WebMap/backend`, and its Dockerfile. Attach the project’s single volume to this service at `/data`. Set `PORT=8000`, `WEBMAP_ENV=production`, `WEBMAP_AUTH_REQUIRED=true`, `WEBMAP_DB_PATH=/data/webmap.sqlite3`, `WEBMAP_DOCUMENT_STORAGE=/data/document_storage`, `WEBMAP_COOKIE_SECURE=true`, `WEBMAP_COOKIE_SAMESITE=none`, and `WEBMAP_CORS_ORIGINS` to the exact Vercel origin. Add `WEBMAP_ADMIN_USERNAME` and a unique `WEBMAP_ADMIN_PASSWORD` of at least 12 characters, plus a random `WEBMAP_AUTH_SECRET` of at least 32 characters. Keep the password and session secret out of GitHub and Vercel frontend variables. The Docker entrypoint assigns the mounted data directory to the app user before dropping privileges.

## Browser cookie and CORS setup

The frontend must send credentialed requests. `WEBMAP_CORS_ORIGINS` must list the exact public frontend origin, with no wildcard. For separate Vercel and backend domains, the session cookie uses `SameSite=None` and `Secure`. Verify registration, login, logout and authenticated API calls over HTTPS after configuring domains. Local Docker defaults to same-site requests and does not require CORS for its nginx proxy.

## Database and document backups

Stop the backend before copying SQLite files, or use SQLite’s online backup API. Back up `webmap.sqlite3` and `document_storage/` in the same backup set. Store backups outside the running container and test restoration to a separate environment. A restore must keep the configured database and document paths together because document rows retain local managed-storage references and SHA-256 values.

When local auth is enabled, startup assigns previously unowned crawl records to the local Admin account so they remain available. Production startup does not automatically claim legacy crawls; after backing up the database and confirming which account should own all unassigned crawl records, run:

```sh
WEBMAP_DB_PATH=/data/webmap.sqlite3 python -m backend.scripts.claim_legacy_crawls \
  --email account@example.org --confirm-all-unassigned
```

This assigns every currently ownerless crawl to that account. It does not delete or rewrite extracted content. Do not run it when ownerless data belongs to multiple people.

## GitHub automation

The Git repository root is the parent directory of `WebMap`. GitHub only discovers workflow files in the repository root `.github/workflows` directory. The current workspace can write within `WebMap`, so it could not install an active repository workflow. When the repository root is writable, add CI steps for the backend unittest suite, frontend build, and dependency/security checks before enabling automatic Vercel production deployments.

## Known production limits

- SQLite is single-instance only and has not been migrated to PostgreSQL.
- There is no S3-compatible document storage adapter.
- Crawl subprocesses persist data on the mounted disk, but graph and opportunity discovery use in-process FastAPI background tasks and are not a durable distributed queue.
- Login rate limiting is process-local. Email verification, password reset, and account recovery are not implemented.
- Combined maps display source-backed per-crawl relationships. They do not infer links between different websites.
- No cloud deployment, account setup, custom domain, DNS, HTTPS endpoint, cloud backup, or production end-to-end run has been performed.
