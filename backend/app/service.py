from sqlalchemy import select

from . import urls as U
from .config import Settings
from .engine import Crawler
from .models import CrawlRun, Site


def create_run(session_factory, url: str, **overrides) -> int:
    if "://" not in url:
        url = "https://" + url
    seed = U.normalize_url(url)
    if seed is None:
        raise ValueError(f"Not a valid http(s) URL: {url}")
    root = U.scope_root(U.urlsplit(seed).hostname)
    with session_factory() as db:
        site = db.execute(select(Site).where(Site.host == root)).scalar_one_or_none()
        if site is None:
            site = Site(host=root)
            db.add(site)
            db.flush()
        run = CrawlRun(site_id=site.id, seed_url=seed,
                       config={k: v for k, v in overrides.items() if v is not None})
        db.add(run)
        db.commit()
        return run.id


async def execute_run(session_factory, settings: Settings, run_id: int) -> None:
    await Crawler(session_factory, settings, run_id).run()
