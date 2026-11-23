"""HTTP fetching (httpx) plus an optional Playwright renderer for JS-only pages."""
import asyncio
import logging
from dataclasses import dataclass

import httpx

from .config import Settings

log = logging.getLogger("scout.fetcher")

HTML_TYPES = {"text/html", "application/xhtml+xml"}
DOC_TYPES = {
    "application/pdf", "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


@dataclass
class FetchResult:
    url: str
    final_url: str | None = None
    status: int | None = None
    content_type: str | None = None
    html: str | None = None
    kind: str = "error"          # html | document | other | error
    error: str | None = None
    retryable: bool = False
    retry_after: float | None = None


class Fetcher:
    def __init__(self, settings: Settings):
        self.s = settings
        self.client = httpx.AsyncClient(
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.5",
                "Accept-Language": "en,hi;q=0.7",
            },
            timeout=settings.request_timeout,
            follow_redirects=True,
            max_redirects=5,
            verify=settings.verify_ssl,
        )

    async def close(self):
        await self.client.aclose()

    async def get_bytes(self, url: str, limit: int = 2_000_000) -> tuple[int | None, bytes | None]:
        """Small helper for robots.txt / sitemaps. Returns (status, body) or (None, None) on network error."""
        try:
            async with self.client.stream("GET", url) as r:
                if r.status_code != 200:
                    return r.status_code, None
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) >= limit:
                        break
                return 200, bytes(buf[:limit])
        except httpx.HTTPError as e:
            log.debug("get_bytes failed %s: %r", url, e)
            return None, None

    async def fetch(self, url: str) -> FetchResult:
        res = FetchResult(url)
        for attempt in range(self.s.max_retries + 1):
            res = await self._once(url)
            if not res.retryable or attempt == self.s.max_retries:
                break
            await asyncio.sleep(min(res.retry_after or (2 ** attempt), 30))
        return res

    async def _once(self, url: str) -> FetchResult:
        try:
            async with self.client.stream("GET", url) as r:
                final = str(r.url)
                ct = r.headers.get("content-type", "").split(";")[0].strip().lower()
                st = r.status_code
                if st in (429, 503) or st >= 500:
                    ra = r.headers.get("retry-after", "")
                    return FetchResult(url, final, st, ct, error=f"http_{st}", retryable=True,
                                       retry_after=float(ra) if ra.isdigit() else None)
                if st >= 400:
                    return FetchResult(url, final, st, ct, error=f"http_{st}")
                if ct in DOC_TYPES:
                    return FetchResult(url, final, st, ct, kind="document")
                if ct and ct not in HTML_TYPES:
                    return FetchResult(url, final, st, ct, kind="other")
                cl = r.headers.get("content-length", "")
                if cl.isdigit() and int(cl) > self.s.max_html_bytes:
                    return FetchResult(url, final, st, ct, error="too_large")
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) > self.s.max_html_bytes:
                        return FetchResult(url, final, st, ct, error="too_large")
                html = bytes(buf).decode(r.encoding or "utf-8", errors="replace")
                return FetchResult(url, final, st, ct or "text/html", html=html, kind="html")
        except httpx.TimeoutException:
            return FetchResult(url, error="timeout", retryable=True)
        except httpx.TooManyRedirects:
            return FetchResult(url, error="too_many_redirects")
        except httpx.ConnectError as e:
            msg = str(e)
            if "CERTIFICATE" in msg.upper() or "SSL" in msg.upper():
                return FetchResult(url, error="ssl_error")
            return FetchResult(url, error="connect_error", retryable=True)
        except httpx.HTTPError as e:
            return FetchResult(url, error=f"http_error:{type(e).__name__}", retryable=True)


class JSRenderer:
    """Lazy Playwright wrapper. Pages are rendered one at a time to stay light on a 16 GB machine."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.available: bool | None = None   # None = not tried yet
        self.error: str | None = None
        self._pw = None
        self._browser = None
        self._lock = asyncio.Lock()

    async def render(self, url: str) -> str | None:
        async with self._lock:
            if self.available is False:
                return None
            if self._browser is None:
                try:
                    from playwright.async_api import async_playwright
                    self._pw = await async_playwright().start()
                    self._browser = await self._pw.chromium.launch()
                    self.available = True
                except Exception as e:  # not installed, or browsers not downloaded
                    self.available, self.error = False, f"{type(e).__name__}: {e}"[:300]
                    return None
            ctx = await self._browser.new_context(user_agent=self.s.user_agent)
            try:
                page = await ctx.new_page()

                async def block_heavy(route):
                    if route.request.resource_type in {"image", "media", "font"}:
                        await route.abort()
                    else:
                        await route.continue_()

                await page.route("**/*", block_heavy)
                await page.goto(url, wait_until="networkidle", timeout=self.s.js_timeout_ms)
                return await page.content()
            except Exception as e:
                log.debug("render failed %s: %r", url, e)
                return None
            finally:
                await ctx.close()

    async def close(self):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
