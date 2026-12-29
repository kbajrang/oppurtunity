from backend.app.database.store import Store, timestamp

class Deduplicator:
    def __init__(self, store: Store): self.store=store
    def enqueue_page(self,crawl_id,url,parent,depth,internal=True):
        with self.store.connect() as db:
            cur=db.execute('INSERT OR IGNORE INTO pages(crawl_id,url,parent_url,depth,discovered_at,is_internal,state) VALUES(?,?,?,?,?,?,?)',(crawl_id,url,parent,depth,timestamp(),int(internal),'queued'))
            if cur.rowcount:self.store.activity(db,crawl_id,'link','Internal page link discovered.',url)
            return cur.rowcount==1
