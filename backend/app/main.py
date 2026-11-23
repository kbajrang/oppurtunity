import asyncio
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import select

from .config import get_settings
from .db import make_session_factory
from .engine import compute_stats
from .models import CrawlLog, CrawlRun, Page
from .service import create_run, execute_run

app = FastAPI(title="Opportunity Scout", version="0.1.0")
_STATIC = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/static", StaticFiles(directory=_STATIC / "static"), name="static")
_sf = None


def sf():
    global _sf
    if _sf is None:
        _sf = make_session_factory()
    return _sf


class CrawlRequest(BaseModel):
    url: str
    max_pages: int | None = None
    max_depth: int | None = None
    max_seconds: int | None = None


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(_STATIC / "index.html")


@app.get("/crawls")
def list_crawls(limit: int = Query(20, ge=1, le=100)):
    with sf()() as db:
        runs = db.execute(select(CrawlRun).order_by(CrawlRun.id.desc()).limit(limit)).scalars().all()
        result = []
        for run in runs:
            result.append({"id": run.id, "seed_url": run.seed_url, "status": run.status,
                           "stop_reason": run.stop_reason, "started_at": run.started_at,
                           "finished_at": run.finished_at,
                           "stats": compute_stats(db, run.site_id, run.id)})
        return result


@app.post("/crawls", status_code=202)
async def start_crawl(req: CrawlRequest, bg: BackgroundTasks):
    try:
        run_id = create_run(sf(), req.url, max_pages=req.max_pages, max_depth=req.max_depth,
                            max_seconds=req.max_seconds)
    except ValueError as e:
        raise HTTPException(422, str(e))
    bg.add_task(execute_run, sf(), get_settings(), run_id)
    return {"run_id": run_id}


@app.get("/crawls/{run_id}")
def crawl_status(run_id: int):
    with sf()() as db:
        run = db.get(CrawlRun, run_id)
        if not run:
            raise HTTPException(404, "run not found")
        live = compute_stats(db, run.site_id, run.id)
        return {"id": run.id, "seed_url": run.seed_url, "status": run.status,
                "stop_reason": run.stop_reason, "started_at": run.started_at,
                "finished_at": run.finished_at, "stats": live}


@app.get("/crawls/{run_id}/pages")
def crawl_pages(run_id: int, state: str | None = None, kind: str | None = None,
                skip_reason: str | None = None, limit: int = Query(100, le=500), offset: int = 0):
    with sf()() as db:
        run = db.get(CrawlRun, run_id)
        if not run:
            raise HTTPException(404, "run not found")
        q = select(Page).where(Page.site_id == run.site_id, Page.last_seen_run_id == run_id)
        for col, val in ((Page.state, state), (Page.kind, kind), (Page.skip_reason, skip_reason)):
            if val:
                q = q.where(col == val)
        rows = db.execute(q.order_by(Page.priority.desc()).limit(limit).offset(offset)).scalars()
        return [{"url": p.url, "kind": p.kind, "state": p.state, "skip_reason": p.skip_reason,
                 "depth": p.depth, "title": p.title, "http_status": p.http_status,
                 "discovered_from": p.discovered_from, "anchor_text": p.anchor_text,
                 "external": p.external, "rendered_js": p.rendered_js, "error": p.error}
                for p in rows]


@app.get("/crawls/{run_id}/log")
def crawl_log(run_id: int, limit: int = Query(200, le=1000)):
    with sf()() as db:
        rows = db.execute(select(CrawlLog).where(CrawlLog.run_id == run_id)
                          .order_by(CrawlLog.id.desc()).limit(limit)).scalars()
        return [{"ts": r.ts, "level": r.level, "event": r.event, "url": r.url, "detail": r.detail} for r in rows]
