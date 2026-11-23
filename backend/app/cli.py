import argparse
import asyncio
import json
import logging
import webbrowser

from .config import get_settings
from .db import make_session_factory
from .models import CrawlRun
from .report import build_report, latest_run_id
from .service import create_run, execute_run


def _announce(html_path, csv_path, open_it: bool) -> None:
    print(f"\nReport (open in browser): {html_path.as_uri()}")
    print(f"CSV of every URL:         {csv_path}")
    if open_it:
        webbrowser.open(html_path.as_uri())


def main() -> None:
    ap = argparse.ArgumentParser(prog="scout")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crawl", help="Crawl a website, then write an HTML report")
    c.add_argument("url")
    c.add_argument("--max-pages", type=int)
    c.add_argument("--max-depth", type=int)
    c.add_argument("--max-seconds", type=int)
    c.add_argument("--db", help="Database URL, e.g. sqlite:///scout.sqlite")
    c.add_argument("--open", action="store_true", help="Open the report in your browser when done")
    c.add_argument("-v", "--verbose", action="store_true")

    r = sub.add_parser("report", help="Write the HTML report for an earlier run")
    r.add_argument("--run", type=int, help="Run id (default: latest)")
    r.add_argument("--db")
    r.add_argument("--open", action="store_true")

    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if getattr(a, "verbose", False) else logging.INFO,
                        format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sf = make_session_factory(a.db)

    if a.cmd == "report":
        run_id = a.run or latest_run_id(sf)
        if not run_id:
            raise SystemExit("No crawl runs found in this database.")
        _announce(*build_report(sf, run_id), a.open)
        return

    settings = get_settings()
    run_id = create_run(sf, a.url, max_pages=a.max_pages, max_depth=a.max_depth, max_seconds=a.max_seconds)
    print(f"Run {run_id} started for {a.url}")
    asyncio.run(execute_run(sf, settings, run_id))
    with sf() as db:
        run = db.get(CrawlRun, run_id)
        print(f"Status: {run.status} ({run.stop_reason})")
        print(json.dumps(run.stats, indent=2))
    _announce(*build_report(sf, run_id), a.open)


if __name__ == "__main__":
    main()