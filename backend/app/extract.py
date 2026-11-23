"""HTML -> title, main text, links. Pure functions, no I/O."""
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

import trafilatura
from selectolax.lexbor import LexborHTMLParser as HTMLParser

JS_ROOT_SELECTORS = ("#root", "#app", "#__next", "#__nuxt", "app-root", "[ng-app]")


@dataclass
class Link:
    url: str            # absolute, not yet normalised
    anchor: str
    context: str
    rel_next: bool = False


@dataclass
class Extracted:
    title: str | None = None
    text: str = ""
    links: list[Link] = field(default_factory=list)
    nofollow: bool = False
    script_count: int = 0
    has_js_root: bool = False


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def extract(html: str, base_url: str) -> Extracted:
    tree = HTMLParser(html)
    out = Extracted()

    t = tree.css_first("title")
    out.title = _clean(t.text()) [:500] if t else None

    robots = tree.css_first('meta[name="robots" i]')
    if robots and "nofollow" in (robots.attributes.get("content") or "").lower():
        out.nofollow = True

    base_tag = tree.css_first("base[href]")
    base = urljoin(base_url, base_tag.attributes["href"]) if base_tag else base_url

    seen: set[str] = set()
    for node in tree.css("a[href], link[rel~=next]"):
        href = (node.attributes.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        absolute = urljoin(base, href)
        rel = (node.attributes.get("rel") or "").lower()
        rel_next = "next" in rel.split()
        if node.tag == "link":
            anchor, ctx = "next", ""
        else:
            anchor = _clean(node.text())
            if not anchor:
                img = node.css_first("img[alt]")
                anchor = _clean((img.attributes.get("alt") if img else "") or
                                node.attributes.get("title") or node.attributes.get("aria-label") or "")
            parent = node.parent
            ctx = _clean(parent.text())[:160] if parent is not None else ""
        if absolute in seen:
            continue
        seen.add(absolute)
        out.links.append(Link(absolute, anchor[:300], ctx, rel_next))

    out.script_count = len(tree.css("script"))

    text = None
    try:
        text = trafilatura.extract(html, url=base_url, include_comments=False,
                                   include_tables=True, favor_recall=True)
    except Exception:
        text = None
    if not text or len(text) < 150:
        t2 = HTMLParser(html)
        t2.strip_tags(["script", "style", "noscript", "svg"])
        fallback = t2.body.text(separator="\n", strip=True) if t2.body else ""
        if len(fallback) > len(text or ""):
            text = fallback
    out.text = (text or "").strip()

    out.has_js_root = any(
        (n := tree.css_first(sel)) is not None and len(_clean(n.text())) < 80
        for sel in JS_ROOT_SELECTORS
    )
    return out


def needs_js(ex: Extracted, min_chars: int) -> bool:
    """Heuristic: nearly empty text + script-heavy shell + few static links => render with a browser."""
    return len(ex.text) < min_chars and len(ex.links) < 15 and (ex.script_count >= 3 or ex.has_js_root)


def content_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()
