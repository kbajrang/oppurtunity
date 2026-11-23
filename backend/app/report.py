"""Static HTML + CSV report for a crawl run. All crawled content is untrusted, so everything is escaped."""
import csv
import html
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, select

from .engine import compute_stats
from .models import CrawlRun, Page, Site

CSS = """
:root{--bg:#fff;--fg:#1d2330;--mut:#667085;--line:#e4e7ec;--card:#f6f7f9;--acc:#1f6feb;--ok:#127a3d;--bad:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#14171d;--fg:#e8eaf0;--mut:#9aa3b2;--line:#2a303c;--card:#1c212b;--acc:#6ea8ff;--ok:#4cc38a;--bad:#ff7b72}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
main{max-width:1150px;margin:0 auto;padding:24px 18px 80px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:34px 0 10px}
.sub{color:var(--mut);font-size:13px}.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:16px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}.card b{display:block;font-size:22px}.card span{color:var(--mut);font-size:12px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mut);font-weight:600}a{color:var(--acc);text-decoration:none;word-break:break-all}a:hover{text-decoration:underline}
.wrap{overflow-x:auto}input{width:100%;max-width:420px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);margin:6px 0 4px}
details summary{cursor:pointer;color:var(--mut)}pre{white-space:pre-wrap;background:var(--card);padding:10px;border-radius:8px;font-size:12px;max-height:320px;overflow:auto}
.tag{display:inline-block;padding:1px 7px;border-radius:999px;background:var(--card);border:1px solid var(--line);font-size:11px;color:var(--mut)}
.bad{color:var(--bad)}.ok{color:var(--ok)}nav a{margin-right:14px;font-size:13px}
"""

JS = """
document.querySelectorAll('input[data-filter]').forEach(function(inp){
  inp.addEventListener('input',function(){
    var q=inp.value.toLowerCase();
    document.querySelectorAll('#'+inp.dataset.filter+' tbody tr').forEach(function(tr){
      tr.style.display=tr.textContent.toLowerCase().indexOf(q)>-1?'':'none';});});});
"""


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def link(url: str, label: str | None = None) -> str:
    href = esc(url) if url.startswith(("http://", "https://")) else "#"
    return f'<a href="{href}" target="_blank" rel="noopener noreferrer">{esc(label or url)}</a>'


def table(tid: str, headers: list[str], rows: list[list[str]], filterable: bool = True) -> str:
    if not rows:
        return '<p class="sub">None.</p>'
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    box = f'<input data-filter="{tid}" placeholder="Filter this table...">' if filterable else ""
    return f'{box}<div class="wrap"><table id="{tid}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def latest_run_id(sf) -> int | None:
    with sf() as db:
        return db.execute(select(func.max(CrawlRun.id))).scalar_one()


def build_report(sf, run_id: int, out_dir: str | Path = "reports") -> tuple[Path, Path]:
    with sf() as db:
        run = db.get(CrawlRun, run_id)
        if run is None:
            raise ValueError(f"No crawl run with id {run_id}")
        site = db.get(Site, run.site_id)
        pages = db.execute(select(Page).where(Page.site_id == run.site_id, Page.last_seen_run_id == run_id)
                           .order_by(Page.depth, Page.url)).scalars().all()
        stats = compute_stats(db, run.site_id, run_id)

    fetched = [p for p in pages if p.state == "fetched"]
    docs = [p for p in pages if p.kind == "document"]
    apps = [p for p in pages if p.kind == "application_link"]
    failed = [p for p in pages if p.state == "failed"]
    skipped = [p for p in pages if p.state == "skipped"]

    cards = [("Pages read", stats["pages_fetched"]), ("Discovered", stats["pages_discovered"]),
             ("Documents", stats["documents_discovered"]), ("Application links", stats["application_links"]),
             ("Skipped", stats["pages_skipped"]), ("Failed", stats["pages_failed"]),
             ("Rendered with JS", stats["rendered_with_js"])]
    cards_html = "".join(f'<div class="card"><b>{n}</b><span>{esc(t)}</span></div>' for t, n in cards)

    page_rows = []
    for p in fetched:
        text = p.text or ""
        snippet = esc(" ".join(text.split())[:220])
        full = f"<details><summary>{snippet}...</summary><pre>{esc(text[:6000])}</pre></details>" if text else ""
        page_rows.append([str(p.depth), link(p.url, p.title or p.url) + f'<br><span class="sub">{esc(p.url)}</span>',
                          ("changed" if p.changed else "") + (" js" if p.rendered_js else ""), full])

    doc_rows = [[link(p.url), esc(p.content_type), '<span class="tag">other domain</span>' if p.external else "",
                 esc(p.anchor_text), link(p.discovered_from) if p.discovered_from else ""] for p in docs]
    app_rows = [[link(p.url), esc(p.anchor_text), link(p.discovered_from) if p.discovered_from else ""] for p in apps]
    fail_rows = [[link(p.url), f'<span class="bad">{esc(p.error)}</span>',
                  link(p.discovered_from) if p.discovered_from else ""] for p in failed]

    by_reason = defaultdict(list)
    for p in skipped:
        by_reason[p.skip_reason or "unknown"].append(p)
    reason_summary = "".join(f'<span class="tag">{esc(r)}: {len(v)}</span> '
                             for r, v in sorted(by_reason.items(), key=lambda kv: -len(kv[1])))
    skip_rows = [[f'<span class="tag">{esc(p.skip_reason)}</span>', link(p.url),
                  esc(p.error) if p.skip_reason in ("duplicate_content", "duplicate_url", "redirect_out_of_scope") else ""]
                 for p in skipped]

    started = run.started_at.strftime("%Y-%m-%d %H:%M UTC") if run.started_at else ""
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Crawl report: {esc(site.host)}</title>
<style>{CSS}</style></head><body><main>
<h1>Crawl report: {esc(site.host)}</h1>
<div class="sub">Run {run.id} &middot; started {esc(started)} &middot; status <b>{esc(run.status)}</b> ({esc(run.stop_reason)}) &middot; seed {link(run.seed_url)}</div>
<div class="cards">{cards_html}</div>
<nav><a href="#pages">Pages read</a><a href="#docs">Documents</a><a href="#apply">Application links</a><a href="#failed">Failed</a><a href="#skipped">Skipped</a></nav>
<h2 id="pages">Pages read ({len(fetched)})</h2>
{table("t-pages", ["Depth", "Page", "Flags", "Text preview"], page_rows)}
<h2 id="docs">Documents found ({len(docs)})</h2><p class="sub">Recorded only. Text extraction arrives in the next milestone.</p>
{table("t-docs", ["Document", "Type", "", "Link text", "Found on"], doc_rows)}
<h2 id="apply">Application links ({len(apps)})</h2>
{table("t-apply", ["Link", "Link text", "Found on"], app_rows)}
<h2 id="failed">Failed ({len(failed)})</h2>
{table("t-failed", ["URL", "Error", "Found on"], fail_rows)}
<h2 id="skipped">Skipped ({len(skipped)})</h2><p>{reason_summary}</p>
{table("t-skipped", ["Reason", "URL", "Detail"], skip_rows)}
</main><script>{JS}</script></body></html>"""

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html_path, csv_path = out / f"run-{run_id}.html", out / f"run-{run_id}-pages.csv"
    html_path.write_text(doc, encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["url", "kind", "state", "skip_reason", "depth", "title", "http_status", "discovered_from", "anchor_text"])
        for p in pages:
            w.writerow([p.url, p.kind, p.state, p.skip_reason or "", p.depth, p.title or "", p.http_status or "",
                        p.discovered_from or "", p.anchor_text or ""])
    return html_path.resolve(), csv_path.resolve()