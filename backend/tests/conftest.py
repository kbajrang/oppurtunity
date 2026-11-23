import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest


def html(title, body):
    return (f"<html><head><title>{title}</title></head><body><nav><a href='/'>Home</a></nav><main>"
            f"<h1>{title}</h1><p>{title} page. This paragraph exists so the page has enough unique text "
            f"for the extractor and for duplicate detection to behave realistically: {title}.</p>{body}"
            f"</main></body></html>")


class Site(BaseHTTPRequestHandler):
    hits: Counter = Counter()

    def log_message(self, *a):
        pass

    def _send(self, status, ctype, body):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        path = u.path
        Site.hits[path] += 1
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if path == "/robots.txt":
            return self._send(200, "text/plain", f"User-agent: *\nDisallow: /private/\nDisallow: /*?secret=\nSitemap: {base}/sitemap.xml\n")
        if path == "/sitemap.xml":
            return self._send(200, "application/xml",
                              f"<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'><url><loc>{base}/hidden-careers</loc></url></urlset>")
        if path == "/":
            return self._send(200, "text/html", html("Home", """
                <a href='/about'>About us</a> <a href='/careers'>Careers</a>
                <a href='/private/secret'>Private</a> <a href='/events/2021/01'>Events</a>
                <a href='/report.pdf'>Annual report</a> <a href='https://external.example.org/x'>Ext</a>
                <a href='https://forms.gle/abc'>Apply here</a> <a href='/logout'>Logout</a>
                <a href='/broken'>Broken</a> <a href='/about?utm_source=x'>About again</a>
                <a href='/search?secret=1'>Secret query</a> <a href='https://facebook.com/x'>FB</a>
                <img src='/logo.png'>"""))
        if path == "/about":
            return self._send(200, "text/html", html("About", "<a href='/about-copy'>Mirror</a>"))
        if path == "/about-copy":
            return self._send(200, "text/html", html("About", "<a href='/about-copy'>Mirror</a>").replace("<nav><a href='/'>Home</a></nav>", ""))
        if path == "/careers":
            if q.get("page") == ["2"]:
                return self._send(200, "text/html", html("Careers page two", "<a href='/jobs/2'>Job 2</a>"))
            return self._send(200, "text/html", html("Careers", """
                <p>Applications are invited for research associates. Last date: 30 November 2026.</p>
                <a href='/jobs/1'>Research Associate</a> <a rel='next' href='/careers?page=2'>Next</a>"""))
        if path.startswith("/jobs/"):
            return self._send(200, "text/html", html("Job " + path[-1], "<a href='/report.pdf'>Notification</a>"))
        if path == "/hidden-careers":
            return self._send(200, "text/html", html("Hidden careers", ""))
        if path.startswith("/events/2021/"):
            n = int(path.rsplit("/", 1)[1])
            nxt = range(2, 13) if n == 1 else [n + 1]   # month 1 fans out like a real calendar archive
            links = " ".join(f"<a href='/events/2021/{m:02d}'>month {m}</a>" for m in nxt)
            return self._send(200, "text/html", html(f"Event month {n}", links))
        if path == "/report.pdf":
            return self._send(200, "application/pdf", b"%PDF-1.4 fake")
        return self._send(404, "text/plain", "nope")


@pytest.fixture()
def site():
    Site.hits = Counter()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", Site.hits
    srv.shutdown()
