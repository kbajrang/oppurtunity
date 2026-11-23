import asyncio

from sqlalchemy import select

from app.config import Settings
from app.db import make_session_factory
from app.models import CrawlLog, CrawlRun, Page
from app.service import create_run, execute_run


def crawl(tmp_path, base, **kw):
    s = Settings(database_url=f"sqlite:///{tmp_path}/t.sqlite", default_delay=0.0, concurrency=3,
                 pattern_cap=5, enable_js_fallback=False, contact="test@example.org")
    sf = make_session_factory(s.database_url)
    run_id = create_run(sf, base + "/", **kw)
    asyncio.run(execute_run(sf, s, run_id))
    return sf, run_id


def pages(sf, run_id):
    with sf() as db:
        run = db.get(CrawlRun, run_id)
        rows = db.execute(select(Page).where(Page.site_id == run.site_id)).scalars().all()
        return run, {p.url.replace(run.seed_url.rstrip("/"), ""): p for p in rows}


def test_full_crawl_behaviour(site, tmp_path):
    base, hits = site
    sf, rid = crawl(tmp_path, base)
    run, p = pages(sf, rid)

    assert run.status == "completed" and run.stop_reason == "frontier_exhausted"
    # recursion, pagination (rel=next) and sitemap-only discovery
    for path in ("/", "/about", "/careers", "/careers?page=2", "/jobs/1", "/jobs/2", "/hidden-careers"):
        assert p[path].state == "fetched", path
    assert "Applications are invited" in p["/careers"].text
    # robots: path rule and wildcard rule; and we never actually requested them
    assert p["/private/secret"].skip_reason == "robots_disallowed"
    assert p["/search?secret=1"].skip_reason == "robots_disallowed"
    assert hits["/private/secret"] == 0 and hits["/search"] == 0
    # documents, application links, externals, blocked, broken
    assert p["/report.pdf"].kind == "document" and p["/report.pdf"].state == "discovered"
    assert hits["/report.pdf"] == 0                      # M1 records documents, does not download them
    forms = [x for u, x in p.items() if "forms.gle" in u][0]
    assert forms.kind == "application_link" and forms.external
    ext = [x for u, x in p.items() if "external.example.org" in u][0]
    assert ext.kind == "external" and ext.skip_reason == "external"
    assert not any("facebook" in u for u in p)
    assert p["/logout"].skip_reason == "blocked_pattern"
    assert p["/broken"].state == "failed" and p["/broken"].error == "http_404"
    # duplicate handling: tracking-param URL collapses, mirrored content is flagged
    assert hits["/about"] == 1
    assert p["/about-copy"].skip_reason == "duplicate_content"
    # trap guard: calendar chain is capped
    events = [x for u, x in p.items() if u.startswith("/events/")]
    assert sum(1 for e in events if e.state == "fetched") <= 5
    assert any(e.skip_reason == "pattern_cap" for e in events)
    # audit trail
    stats = run.stats
    assert stats["pages_fetched"] >= 9 and stats["documents_discovered"] == 1
    assert stats["skipped_reasons"]["robots_disallowed"] == 2
    with sf() as db:
        assert db.execute(select(CrawlLog).where(CrawlLog.run_id == rid, CrawlLog.event == "fetched")).first()


def test_budget_and_incremental_rerun(site, tmp_path):
    base, hits = site
    sf, rid = crawl(tmp_path, base, max_pages=3)
    run, p = pages(sf, rid)
    assert run.status == "stopped" and run.stop_reason == "max_pages"
    assert sum(1 for x in p.values() if x.state == "fetched") <= 3
    assert any(x.skip_reason == "budget_exhausted" for x in p.values())

    # second run on the same site reuses page rows (no duplicates) and flags unchanged content
    s = Settings(database_url=f"sqlite:///{tmp_path}/t.sqlite", default_delay=0.0, pattern_cap=5, enable_js_fallback=False)
    rid2 = create_run(sf, base + "/")
    asyncio.run(execute_run(sf, s, rid2))
    run2, p2 = pages(sf, rid2)
    assert run2.site_id == run.site_id
    assert len(p2) == len({x.url for x in p2.values()})
    assert p2["/careers"].changed is False and p2["/careers"].first_seen_run_id == rid
