from urllib.robotparser import RobotFileParser
from urllib.parse import urljoin

class RobotsPolicy:
    """Small parser helper for sitemap declarations; Scrapy enforces allow/disallow rules."""
    @staticmethod
    def robots_url(site_url: str) -> str:
        from urllib.parse import urlsplit, urlunsplit
        p=urlsplit(site_url);return urlunsplit((p.scheme,p.netloc,'/robots.txt','',''))
    @staticmethod
    def sitemap_urls(text: str, base_url: str) -> list[str]:
        out=[]
        for line in text.splitlines():
            if line.lower().startswith('sitemap:'):
                value=line.split(':',1)[1].strip()
                if value:out.append(urljoin(base_url,value))
        return list(dict.fromkeys(out))
    @staticmethod
    def can_fetch(text: str, user_agent: str, url: str) -> bool:
        parser=RobotFileParser();parser.parse(text.splitlines());return parser.can_fetch(user_agent,url)
