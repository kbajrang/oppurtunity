"""The crawl engine: best-first frontier, politeness, budgets, de-duplication, full audit trail."""
import asyncio
import heapq
import itertools
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, select

from . import urls as U
from .config import Settings
from .extract import content_hash, extract, needs_js
from .fetcher import Fetcher, JSRenderer
from .models import CrawlLog, CrawlRun, Page, Site, utcnow
from .robots import RobotsCache
from .scoring import link_priority
from .sitemap import collect_sitemap_urls

log = logging.getLogger("scout.crawler")


@dataclass
class HostState:
    delay: float
    next_time: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class Crawler:
    def __init__(self, session_factory, settings: Settings, run_id: int,
                 fetcher: Fetcher | None = None, renderer: JSRenderer | None = None):
        self.sf, self.s, self.run_id = session_factory, settings, run_id
        self.fetcher = fetcher or Fetcher(settings)
        self.renderer = renderer if renderer is not None else (
            JSRenderer(settings) if settings.enable_js_fallback else None)
        self.heap: list = []
        self._seq = itertools.count()
        self.known: set[str] = set()
        self.hashes: dict[str, str] = {}
        self.pattern_counts: Counter = Counter()
        self.hosts: dict[str, HostState] = {}
        self.counters: Counter = Counter()
        self.reserved = 0
        self.in_flight = 0
        self.stop_reason: str | None = None
        self._js_warned = False

    # ------------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        self.db = self.sf()
        run = self.db.get(CrawlRun, self.run_id)
        site = self.db.get(Site, run.site_id)
        self.site_id = site.id
        cfg = run.config or {}
        self.max_pages = int(cfg.get("max_pages", self.s.max_pages))
        self.max_depth = int(cfg.get("max_depth", self.s.max_depth))
        max_seconds = float(cfg.get("max_seconds", self.s.max_seconds))
        self.deadline = time.monotonic() + max_seconds

        seed = U.normalize_url(run.seed_url)
        sp = urlsplit(seed)
        self.scope_root = U.scope_root(sp.hostname)
        self.seed_scheme = sp.scheme
        self.robots = RobotsCache(self.fetcher, self.s.user_agent, self.s.max_robots_delay)
        try:
            await self._log("info", "start", seed, f"max_pages={self.max_pages} max_depth={self.max_depth}")
            await self._seed(seed)
            workers = [asyncio.create_task(self._worker()) for _ in range(self.s.concurrency)]
            await asyncio.gather(*workers)
            self._finalize(run, failed=False)
        except Exception as e:
            log.exception("crawl failed")
            await self._log("error", "crashed", None, f"{type(e).__name__}: {e}")
            self._finalize(run, failed=True)
        finally:
            await self.fetcher.close()
            if self.renderer:
                await self.renderer.close()
            self.db.close()

    async def _seed(self, seed: str) -> None:
        await self._consider(seed, None, 0, None, "(seed)", forced_priority=10.0)
        rob = await self.robots.get(seed)
        await self._log("info", "robots", seed,
                        f"disallow_all={rob.disallow_all} crawl_delay={rob.delay} sitemaps={len(rob.sitemaps)}")
        if rob.disallow_all:
            return
        origin = f"{urlsplit(seed).scheme}://{urlsplit(seed).netloc}"
        found = await collect_sitemap_urls(self.fetcher, rob.sitemaps or [f"{origin}/sitemap.xml"],
                                           self.s.sitemap_url_limit)
        await self._log("info", "sitemap", None, f"{len(found)} urls")
        for u in found:
            await self._consider(u, None, 1, None, "(sitemap)")
        self.db.commit()

    async def _worker(self) -> None:
        while True:
            item = self._pop()
            if item is None:
                if self.stop_reason or (not self.heap and self.in_flight == 0):
                    return
                await asyncio.sleep(0.05)
                continue
            self.in_flight += 1
            try:
                await self._process(item)
            except Exception as e:
                log.exception("process failed for %s", item[2])
                await self._log("error", "process_error", item[2], f"{type(e).__name__}: {e}")
            finally:
                self.in_flight -= 1
                self.db.commit()

    def _pop(self):
        if self.stop_reason:
            return None
        if self.reserved >= self.max_pages:
            self.stop_reason = "max_pages"
            return None
        if time.monotonic() > self.deadline:
            self.stop_reason = "time_limit"
            return None
        if not self.heap:
            return None
        self.reserved += 1
        return heapq.heappop(self.heap)

    # ------------------------------------------------------------------ discovery
    def _align_scheme(self, url: str) -> str:
        p = urlsplit(url)
        if p.scheme != self.seed_scheme and U.host_in_scope(p.hostname, self.scope_root):
            return urlunsplit((self.seed_scheme, *p[1:]))
        return url

    async def _consider(self, raw: str, base: str | None, depth: int, from_url: str | None,
                        anchor: str, context: str = "", rel_next: bool = False,
                        forced_priority: float | None = None) -> None:
        url = U.normalize_url(raw, base)
        if url is None:
            return
        url = self._align_scheme(url)
        if url in self.known:
            return
        self.known.add(url)
        host = urlsplit(url).hostname
        common = dict(depth=depth, discovered_from=from_url, anchor_text=(anchor or "")[:300])

        if not U.host_in_scope(host, self.scope_root):
            self._record_external(url, anchor, common)
            return
        if len(url) > 1500:
            self.counters["url_too_long"] += 1
            return
        kind = U.classify(url)
        if kind == "asset":
            self.counters["assets_ignored"] += 1
            return
        rob = await self.robots.get(url)
        if not rob.allowed(url):
            self._upsert(url, "skipped", kind=kind, skip_reason="robots_disallowed", **common)
            return
        if kind == "document":
            self._upsert(url, "discovered", kind="document", content_type=U.doc_ext(url),
                         priority=link_priority(url, anchor, context, depth), **common)
            return
        if U.is_blocked(url):
            self._upsert(url, "skipped", skip_reason="blocked_pattern", **common)
            return
        if U.looks_like_trap(url):
            self._upsert(url, "skipped", skip_reason="trap_pattern", **common)
            return
        if depth > self.max_depth:
            self._upsert(url, "skipped", skip_reason="max_depth", **common)
            return
        key = U.pattern_key(url)
        if self.pattern_counts[key] >= self.s.pattern_cap:
            self._upsert(url, "skipped", skip_reason="pattern_cap", **common)
            return
        self.pattern_counts[key] += 1
        prio = forced_priority if forced_priority is not None else link_priority(
            url, anchor, context, depth, rel_next)
        self._upsert(url, "queued", priority=prio, **common)
        heapq.heappush(self.heap, (-prio, next(self._seq), url, depth, from_url, anchor))

    def _record_external(self, url: str, anchor: str, common: dict) -> None:
        host = urlsplit(url).hostname
        if U.is_social(host):
            self.counters["social_ignored"] += 1
            return
        if U.classify(url) == "document":      # PDFs hosted on a CDN / bucket are still valuable
            self._upsert(url, "discovered", kind="document", external=True,
                         content_type=U.doc_ext(url), **common)
        elif U.is_application_link(url, anchor):
            self._upsert(url, "discovered", kind="application_link", external=True, **common)
        elif self.counters["externals_recorded"] < self.s.externals_record_cap:
            self.counters["externals_recorded"] += 1
            self._upsert(url, "skipped", kind="external", external=True, skip_reason="external", **common)

    # ------------------------------------------------------------------ processing
    async def _host_state(self, url: str) -> HostState:
        netloc = urlsplit(url).netloc
        if netloc not in self.hosts:
            rob = await self.robots.get(url)
            self.hosts[netloc] = HostState(delay=max(self.s.default_delay, rob.delay))
        return self.hosts[netloc]

    async def _wait_turn(self, st: HostState) -> None:
        async with st.lock:
            wait = st.next_time - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            st.next_time = time.monotonic() + st.delay

    async def _process(self, item) -> None:
        _, _, url, depth, from_url, anchor = item
        page = self._get(url)
        st = await self._host_state(url)
        await self._wait_turn(st)
        res = await self.fetcher.fetch(url)
        page.fetched_at = utcnow()
        page.http_status = res.status
        page.content_type = res.content_type or page.content_type

        if res.kind == "error":
            page.state, page.error, page.skip_reason = "failed", res.error, None
            if res.status in (429, 503):
                st.delay = min(max(st.delay * 2, 2.0), 30.0)
            await self._log("warn", "fetch_failed", url, res.error)
            return

        final = self._align_scheme(U.normalize_url(res.final_url) or url)
        if final != url:
            if not U.host_in_scope(urlsplit(final).hostname, self.scope_root):
                page.state, page.skip_reason, page.error = "skipped", "redirect_out_of_scope", final
                await self._log("warn", "redirect_out_of_scope", url, final)
                return
            if not (await self.robots.get(final)).allowed(final):
                page.state, page.skip_reason, page.error = "skipped", "robots_disallowed", final
                return
            if final in self.known:
                page.state, page.skip_reason, page.error = "skipped", "duplicate_url", final
                return
            self.known.add(final)

        if res.kind == "document":
            page.kind, page.state, page.skip_reason = "document", "discovered", None
            return
        if res.kind == "other":
            page.state, page.skip_reason = "skipped", "non_html"
            return

        ex = extract(res.html, final)
        rendered = False
        if self.renderer and needs_js(ex, self.s.js_min_text_chars):
            html2 = await self.renderer.render(url)
            if html2:
                ex, rendered = extract(html2, final), True
            elif self.renderer.available is False and not self._js_warned:
                self._js_warned = True
                await self._log("warn", "js_unavailable", url, self.renderer.error)

        h = content_hash(ex.text)
        page.title = ex.title
        if len(ex.text) > 100 and h in self.hashes and self.hashes[h] != url:
            page.state, page.skip_reason, page.error = "skipped", "duplicate_content", self.hashes[h]
            return
        self.hashes[h] = url
        page.changed = page.content_hash is not None and page.content_hash != h
        page.content_hash, page.text = h, ex.text
        page.rendered_js, page.links_count = rendered, len(ex.links)
        page.state, page.skip_reason, page.error = "fetched", None, None
        await self._log("info", "fetched", url, f"depth={depth} links={len(ex.links)} js={rendered}")

        if not ex.nofollow:
            for link in ex.links:
                await self._consider(link.url, None, depth + 1, url, link.anchor, link.context, link.rel_next)

    # ------------------------------------------------------------------ persistence helpers
    def _get(self, url: str) -> Page:
        page = self.db.execute(select(Page).where(Page.site_id == self.site_id, Page.url == url)).scalar_one_or_none()
        if page is None:
            page = Page(site_id=self.site_id, url=url, first_seen_run_id=self.run_id)
            self.db.add(page)
        page.last_seen_run_id = self.run_id
        return page

    def _upsert(self, url: str, state: str, kind: str = "html", skip_reason: str | None = None, **fields) -> Page:
        page = self._get(url)
        page.state, page.kind, page.skip_reason, page.error = state, kind, skip_reason, None
        for k, v in fields.items():
            setattr(page, k, v)
        return page

    async def _log(self, level: str, event: str, url: str | None, detail: str | None = None) -> None:
        self.db.add(CrawlLog(run_id=self.run_id, level=level, event=event, url=url, detail=(detail or "")[:2000]))

    def _finalize(self, run: CrawlRun, failed: bool) -> None:
        reason = "budget_exhausted" if self.stop_reason == "max_pages" else (self.stop_reason or "")
        if self.stop_reason:
            for p in self.db.execute(select(Page).where(
                    Page.site_id == self.site_id, Page.last_seen_run_id == self.run_id,
                    Page.state == "queued")).scalars():
                p.state, p.skip_reason = "skipped", reason
        run.status = "failed" if failed else ("stopped" if self.stop_reason else "completed")
        run.stop_reason = "error" if failed else (self.stop_reason or "frontier_exhausted")
        run.finished_at = utcnow()
        self.db.flush()
        run.stats = {**compute_stats(self.db, self.site_id, self.run_id), "ignored": dict(self.counters)}
        self.db.commit()


def compute_stats(db, site_id: int, run_id: int) -> dict:
    rows = db.execute(
        select(Page.state, Page.kind, Page.skip_reason, Page.rendered_js, func.count())
        .where(Page.site_id == site_id, Page.last_seen_run_id == run_id)
        .group_by(Page.state, Page.kind, Page.skip_reason, Page.rendered_js)).all()
    stats = {"pages_discovered": 0, "pages_fetched": 0, "pages_failed": 0, "pages_queued": 0,
             "pages_skipped": 0, "documents_discovered": 0, "application_links": 0,
             "external_links": 0, "rendered_with_js": 0, "skipped_reasons": {}}
    for state, kind, reason, js, n in rows:
        stats["pages_discovered"] += n
        if state == "fetched":
            stats["pages_fetched"] += n
            if js:
                stats["rendered_with_js"] += n
        elif state == "failed":
            stats["pages_failed"] += n
        elif state == "queued":
            stats["pages_queued"] += n
        elif state == "skipped":
            stats["pages_skipped"] += n
            stats["skipped_reasons"][reason] = stats["skipped_reasons"].get(reason, 0) + n
        if kind == "document":
            stats["documents_discovered"] += n
        elif kind == "application_link":
            stats["application_links"] += n
        elif kind == "external":
            stats["external_links"] += n
    return stats
