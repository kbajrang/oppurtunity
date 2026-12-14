import argparse
import os
from scrapy.crawler import CrawlerProcess
from backend.app.config import USER_AGENT, REQUEST_DELAY, CONCURRENT_REQUESTS, REQUEST_TIMEOUT, MAX_RETRIES
from backend.app.crawler.spider import WebMapSpider, PublicHostMiddleware
from backend.app.database.store import Store, timestamp


def run(crawl_id: str, database: str):
    store=Store(database)
    with store.connect() as db:
        db.execute('UPDATE crawls SET status="running",updated_at=? WHERE id=?',(timestamp(),crawl_id))
        options=db.execute('SELECT options_json FROM crawls WHERE id=?',(crawl_id,)).fetchone()
    import json
    settings=json.loads(options['options_json']) if options else {}
    process=CrawlerProcess(settings={
      'BOT_NAME':'webmap','USER_AGENT':USER_AGENT,'ROBOTSTXT_OBEY':True,
      'DOWNLOAD_DELAY':max(0.25,REQUEST_DELAY),'CONCURRENT_REQUESTS':max(1,min(8,CONCURRENT_REQUESTS)),
      'DOWNLOAD_TIMEOUT':int(settings.get('maxPageLoadTime',REQUEST_TIMEOUT)),'RETRY_TIMES':MAX_RETRIES,'TELNETCONSOLE_ENABLED':False,
      'COOKIES_ENABLED':False,'REDIRECT_ENABLED':True,
      'DOWNLOADER_MIDDLEWARES':{'backend.app.crawler.spider.PublicHostMiddleware':650},
      'DOWNLOAD_MAXSIZE':max(int(settings.get('maxPageBytes',2_000_000)),int(settings.get('maxDocumentBytes',25_000_000))),'LOG_LEVEL':'WARNING'
    })
    os.environ['WEBMAP_MAX_INTERACTIONS']=str(settings.get('maxInteractionCount',20))
    os.environ['WEBMAP_PAGE_LOAD_TIMEOUT_MS']=str(int(settings.get('maxPageLoadTime',12))*1000)
    os.environ['WEBMAP_DYNAMIC_WAIT_MS']=str(int(float(settings.get('dynamicWaitTime',1.5))*1000))
    os.environ['WEBMAP_MAX_PAGE_CHARS']=str(int(settings.get('maxPageBytes',2_000_000)))
    os.environ['WEBMAP_INSPECT_INTERACTIVE']='1' if settings.get('inspectInteractive',True) else '0'
    process.crawl(WebMapSpider,crawl_id=crawl_id,store_path=database)
    process.start(stop_after_crawl=True,install_signal_handlers=False)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('crawl_id');parser.add_argument('database');args=parser.parse_args();run(args.crawl_id,args.database)
