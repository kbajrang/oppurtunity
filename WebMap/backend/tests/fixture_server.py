"""Local-only deterministic crawl target used for manual end-to-end checks."""
from http.server import HTTPServer
from backend.tests.test_crawler import FixtureHandler

if __name__=='__main__':
    server=HTTPServer(('127.0.0.1',8765),FixtureHandler)
    print('Fixture website listening on http://127.0.0.1:8765/',flush=True)
    server.serve_forever()
