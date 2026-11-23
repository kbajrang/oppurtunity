"""robots.txt handling (RFC 9309 semantics) using Protego, which supports wildcards unlike urllib."""
import asyncio
from urllib.parse import urlsplit

from protego import Protego


class RobotsEntry:
    def __init__(self, parser: Protego | None, disallow_all: bool, user_agent: str, max_delay: float):
        self._p, self.disallow_all, self._ua = parser, disallow_all, user_agent
        delay = parser.crawl_delay(user_agent) if parser else None
        self.delay = min(float(delay), max_delay) if delay else 0.0
        self.sitemaps = list(parser.sitemaps) if parser else []

    def allowed(self, url: str) -> bool:
        if self.disallow_all:
            return False
        return True if self._p is None else bool(self._p.can_fetch(url, self._ua))


class RobotsCache:
    """4xx on robots.txt => no restrictions; 5xx / network failure => assume full disallow (RFC 9309)."""

    def __init__(self, fetcher, user_agent: str, max_delay: float = 10.0):
        self.fetcher, self.ua, self.max_delay = fetcher, user_agent, max_delay
        self._cache: dict[str, RobotsEntry] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get(self, url: str) -> RobotsEntry:
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin in self._cache:
            return self._cache[origin]
        lock = self._locks.setdefault(origin, asyncio.Lock())
        async with lock:
            if origin not in self._cache:
                self._cache[origin] = await self._load(origin)
        return self._cache[origin]

    async def _load(self, origin: str) -> RobotsEntry:
        status, body = None, None
        for _ in range(2):
            status, body = await self.fetcher.get_bytes(f"{origin}/robots.txt", limit=500_000)
            if status is not None and status < 500:
                break
        if status == 200 and body is not None:
            parser = Protego.parse(body.decode("utf-8", errors="replace"))
            return RobotsEntry(parser, False, self.ua, self.max_delay)
        if status is not None and 400 <= status < 500:
            return RobotsEntry(None, False, self.ua, self.max_delay)
        return RobotsEntry(None, True, self.ua, self.max_delay)
