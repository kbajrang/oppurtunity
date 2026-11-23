"""Sitemap discovery. XML is untrusted, so parsing goes through defusedxml."""
import gzip

from defusedxml import ElementTree as ET


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_sitemap(content: bytes) -> tuple[str, list[str]]:
    """Returns ('index'|'urlset'|'unknown', [loc, ...])."""
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)[:20_000_000]
    root = ET.fromstring(content)
    kind = {"sitemapindex": "index", "urlset": "urlset"}.get(_local(root.tag), "unknown")
    locs = [(el.text or "").strip() for el in root.iter() if _local(el.tag) == "loc" and el.text]
    return kind, locs


async def collect_sitemap_urls(fetcher, start_urls: list[str], limit: int, max_files: int = 15) -> list[str]:
    queue, seen_files, found, seen = list(start_urls), set(), [], set()
    while queue and len(seen_files) < max_files and len(found) < limit:
        sm = queue.pop(0)
        if sm in seen_files:
            continue
        seen_files.add(sm)
        status, body = await fetcher.get_bytes(sm, limit=10_000_000)
        if status != 200 or not body:
            continue
        try:
            kind, locs = parse_sitemap(body)
        except Exception:
            continue
        if kind == "index":
            queue.extend(locs)
        else:
            for u in locs:
                if u not in seen:
                    seen.add(u)
                    found.append(u)
                    if len(found) >= limit:
                        break
    return found
