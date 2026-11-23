"""URL normalisation, scope rules and trap detection."""
import os
import re
from collections import Counter
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

ASSET_EXT = {".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".bmp", ".css", ".js",
             ".mjs", ".map", ".woff", ".woff2", ".ttf", ".eot", ".otf", ".mp3", ".mp4", ".avi",
             ".mov", ".wmv", ".webm", ".m4a", ".wav"}
DOC_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
           ".rtf", ".csv", ".zip", ".rar", ".7z"}

TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "msclkid", "yclid", "_ga", "phpsessid",
                   "sessionid", "sid"}
BLOCKED_QUERY_KEYS = {"replytocom", "share", "print", "print_view"}

BLOCKED_PATH_RE = re.compile(
    r"(?:^|/)(?:wp-admin|wp-login\.php|wp-json|xmlrpc\.php|cdn-cgi|login|logout|signin|sign-in|"
    r"signout|my-account|cart|checkout|feed)(?:/|$|\.)", re.I)

SOCIAL_HOSTS = ("facebook.com", "twitter.com", "x.com", "instagram.com", "linkedin.com",
                "youtube.com", "youtu.be", "whatsapp.com", "wa.me", "t.me", "pinterest.com",
                "telegram.me")
FORM_HOSTS = ("forms.gle", "typeform.com", "airtable.com", "surveymonkey.com", "jotform.com",
              "forms.office.com", "forms.microsoft.com", "forms.zohopublic.com", "zohoforms.com")
APPLY_ANCHOR_RE = re.compile(r"\b(apply|application form|submit (an )?(application|proposal)|register here)\b", re.I)


def normalize_url(url: str, base: str | None = None) -> str | None:
    """Canonical form used for de-duplication. Returns None for non-http(s) or unparseable URLs."""
    try:
        url = url.strip()
        if base:
            url = urljoin(base, url)
        p = urlsplit(url)
        if p.scheme not in ("http", "https"):
            return None
        host = (p.hostname or "").lower().rstrip(".")
        if not host:
            return None
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
        port = p.port
    except ValueError:
        return None
    netloc = host
    if port and not ((p.scheme == "http" and port == 80) or (p.scheme == "https" and port == 443)):
        netloc += f":{port}"
    path = re.sub(r";jsessionid=[^/?#]*", "", p.path, flags=re.I)
    path = re.sub(r"/{2,}", "/", path) or "/"
    path = quote(path, safe="/%:@!$&'()*+,;=-._~")
    pairs = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS]
    query = urlencode(sorted(pairs))
    return urlunsplit((p.scheme, netloc, path, query, ""))


def scope_root(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def host_in_scope(host: str, root: str) -> bool:
    host = scope_root(host)
    return host == root or host.endswith("." + root)


def classify(url: str) -> str:
    ext = os.path.splitext(urlsplit(url).path.lower())[1]
    if ext in ASSET_EXT:
        return "asset"
    if ext in DOC_EXT:
        return "document"
    return "html"


def doc_ext(url: str) -> str:
    return os.path.splitext(urlsplit(url).path.lower())[1]


def is_social(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def is_application_link(url: str, anchor: str = "") -> bool:
    p = urlsplit(url)
    host = p.hostname or ""
    if any(host == h or host.endswith("." + h) for h in FORM_HOSTS):
        return True
    if host.endswith("docs.google.com") and p.path.startswith("/forms"):
        return True
    return bool(APPLY_ANCHOR_RE.search(anchor or ""))


def is_blocked(url: str) -> bool:
    p = urlsplit(url)
    if BLOCKED_PATH_RE.search(p.path):
        return True
    keys = {k.lower() for k, _ in parse_qsl(p.query, keep_blank_values=True)}
    return bool(keys & BLOCKED_QUERY_KEYS)


def looks_like_trap(url: str) -> bool:
    segs = [s for s in urlsplit(url).path.split("/") if s]
    if len(segs) > 12 or len(url) > 600:
        return True
    return any(c >= 3 for c in Counter(segs).values())


def pattern_key(url: str) -> str:
    """URL 'shape': digits collapsed, query values ignored. Used to cap calendars/pagination/archives."""
    p = urlsplit(url)
    path = "/".join(re.sub(r"\d+", "#", s) for s in p.path.split("/"))
    qkeys = ",".join(sorted({k for k, _ in parse_qsl(p.query, keep_blank_values=True)}))
    return f"{p.hostname}{path}?{qkeys}"
