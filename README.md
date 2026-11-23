# Opportunity Scout

Opportunity Scout maps a public website and surfaces its application links, downloadable documents, and relevant pages. It follows the site's `robots.txt`, spaces requests politely, and keeps each research run's findings and activity log together.

## Start the dashboard

Run these commands from the project root (the folder containing this README):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cp .env.example .env
```

The example settings use a local SQLite database, so no database service is needed for a first run. Start the dashboard from the same project root:

```bash
python -m uvicorn backend.app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Enter a domain or URL, adjust the optional page, depth, and time limits if needed, and choose **Start scouting**.

To use PostgreSQL instead, start the bundled database from the project root with `docker compose up -d db`, then set `OPPS_DATABASE_URL=postgresql+psycopg://opps:opps@localhost:5432/opps` in the root `.env` file.

The dashboard updates while the crawl runs. It groups application links, documents, explored pages, and pages that need a look; each result links back to its source. Previous runs remain available in Research history, and the active run can be exported as CSV. Interactive API documentation is at `/docs`.

## Command line

You can also run a crawl and create a standalone HTML report:

```bash
python -m backend.app.cli crawl https://example.org --open
```

Reports and CSV files are written to `reports/` by default. To regenerate a report for a previous run, use `python -m backend.app.cli report --run RUN_ID --open`.

## Optional JavaScript rendering

The crawler can retry pages that need a browser renderer. Install the optional requirements and Chromium if you want to enable that path:

```bash
python -m pip install -r backend/requirements-js.txt
playwright install chromium
```

## Project layout

- `backend/app/` — FastAPI service, crawler, storage, scoring, and report generation.
- `backend/tests/` — crawler and utility tests.
- `frontend/` — responsive browser dashboard served by FastAPI.
- `docker/` — PostgreSQL initialization scripts.

The API includes `POST /crawls` to start a run, `GET /crawls` to list recent runs, `GET /crawls/{id}` for status and counts, and run-specific endpoints for pages and activity logs.
