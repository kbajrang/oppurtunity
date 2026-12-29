from __future__ import annotations
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode

TRACKING = {'fbclid','gclid','mc_cid','mc_eid'}

def normalize_url(url: str, base: str | None = None) -> str | None:
    raw=(url or '').strip().replace('\\','/')
    if not raw:return None
    if base:url=urljoin(base.strip().replace('\\','/'),raw)
    else:url=raw
    try:p=urlsplit(url.strip())
    except ValueError:return None
    if p.scheme.lower() not in ('http','https') or not p.hostname:return None
    try:host=p.hostname.encode('idna').decode('ascii').lower()
    except UnicodeError:return None
    if p.username or p.password:return None
    port=p.port
    netloc=host if port is None or (p.scheme.lower(),port) in (('http',80),('https',443)) else f'{host}:{port}'
    path=(p.path or '/').replace('%5C','/').replace('%5c','/')
    query=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not (k.lower().startswith('utm_') or k.lower() in TRACKING)])
    return urlunsplit((p.scheme.lower(),netloc,path,query,''))

def is_internal(url: str, domain: str, include_subdomains=False) -> bool:
    host=(urlsplit(url).hostname or '').lower().rstrip('.')
    domain=domain.lower().rstrip('.')
    return host==domain or (include_subdomains and host.endswith('.'+domain))
