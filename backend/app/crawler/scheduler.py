import os
import signal
import subprocess
import sys
from pathlib import Path
from threading import RLock
from backend.app.database.store import Store, timestamp

class CrawlScheduler:
    def __init__(self,store:Store):
        self.store=store;self.lock=RLock();self.processes={}
        # Preserve and suspend worker processes if the API is restarted.
        with self.store.connect() as db:
            rows=db.execute('SELECT id,worker_pid FROM crawls WHERE status="running"').fetchall()
            for row in rows:
                pid=row['worker_pid']
                if pid and not self._stored_worker_matches(pid,row['id']):pid=None
                if pid:
                    try:os.kill(pid,signal.SIGSTOP)
                    except OSError:pid=None
                db.execute('UPDATE crawls SET status="paused",worker_pid=?,updated_at=? WHERE id=?',(pid,timestamp(),row['id']))
    def recover_incomplete(self):
        """Resume queued jobs and repair falsely completed jobs with queued pages."""
        with self.store.connect() as db:
            rows=db.execute('''SELECT c.id,c.status FROM crawls c
                WHERE c.status='queued' OR (c.status='complete' AND EXISTS
                (SELECT 1 FROM pages p WHERE p.crawl_id=c.id AND p.state='queued'))''').fetchall()
            for row in rows:
                if row['status']=='complete':
                    db.execute('UPDATE crawls SET status="queued",stage="crawling",finished_at=NULL,last_error=NULL,updated_at=? WHERE id=?',(timestamp(),row['id']))
                    self.store.activity(db,row['id'],'error','Previous run was marked complete with pages still queued; retrying the unfinished crawl.')
        for row in rows:
            try:self.start(row['id'])
            except Exception as exc:
                with self.store.connect() as db:
                    message=f'Could not start crawler worker: {exc}'
                    db.execute('UPDATE crawls SET status="failed",stage="error",last_error=?,updated_at=?,finished_at=?,worker_pid=NULL WHERE id=?',(message,timestamp(),timestamp(),row['id']))
                    self.store.activity(db,row['id'],'error',message)
    @staticmethod
    def _stored_worker_matches(pid,crawl_id):
        try:
            command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True,timeout=2).strip()
            return 'backend.app.crawler.worker' in command and str(crawl_id) in command
        except (OSError,subprocess.SubprocessError):return False
    def active_count(self):
        with self.lock:
            return sum(1 for proc in self.processes.values() if proc.poll() is None)
    def start(self,crawl_id):
        with self.lock:
            process=self.processes.get(crawl_id)
            if process and process.poll() is None:return
            with self.store.connect() as db:db.execute('UPDATE crawls SET status="running",updated_at=? WHERE id=?',(timestamp(),crawl_id))
            root=Path(__file__).resolve().parents[3]
            process=subprocess.Popen([sys.executable,'-m','backend.app.crawler.worker',crawl_id,self.store.path],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            self.processes[crawl_id]=process
            with self.store.connect() as db:db.execute('UPDATE crawls SET worker_pid=?,status="running",updated_at=? WHERE id=?',(process.pid,timestamp(),crawl_id))
    def pause(self,crawl_id):
        with self.lock:
            proc=self.processes.get(crawl_id)
            if proc and proc.poll() is None:os.kill(proc.pid,signal.SIGSTOP)
            else:
                crawl=self.store.get_crawl(crawl_id);pid=crawl and crawl.get('worker_pid')
                if pid and self._stored_worker_matches(pid,crawl_id):
                    try:os.kill(pid,signal.SIGSTOP)
                    except OSError:pass
            with self.store.connect() as db:db.execute('UPDATE crawls SET status="paused",updated_at=? WHERE id=?',(timestamp(),crawl_id));self.store.activity(db,crawl_id,'info','Crawl paused by user.')
    def resume(self,crawl_id):
        with self.lock:
            proc=self.processes.get(crawl_id)
            if proc and proc.poll() is None:
                os.kill(proc.pid,signal.SIGCONT)
                with self.store.connect() as db:db.execute('UPDATE crawls SET status="running",updated_at=? WHERE id=?',(timestamp(),crawl_id))
            else:
                crawl=self.store.get_crawl(crawl_id);pid=crawl and crawl.get('worker_pid')
                resumed=False
                if pid and self._stored_worker_matches(pid,crawl_id):
                    try:os.kill(pid,signal.SIGCONT);resumed=True
                    except OSError:resumed=False
                if resumed:
                    with self.store.connect() as db:db.execute('UPDATE crawls SET status="running",updated_at=? WHERE id=?',(timestamp(),crawl_id))
                else:self.start(crawl_id)
    def cancel(self,crawl_id):
        with self.lock:
            proc=self.processes.get(crawl_id)
            if proc and proc.poll() is None:
                try:
                    pgid=os.getpgid(proc.pid)
                    os.killpg(pgid,signal.SIGCONT)
                    os.killpg(pgid,signal.SIGTERM)
                except OSError:
                    proc.terminate()
            else:
                crawl=self.store.get_crawl(crawl_id);pid=crawl and crawl.get('worker_pid')
                if pid and self._stored_worker_matches(pid,crawl_id):
                    try:
                        pgid=os.getpgid(pid)
                        os.killpg(pgid,signal.SIGCONT)
                        os.killpg(pgid,signal.SIGTERM)
                    except OSError:
                        try:os.kill(pid,signal.SIGCONT);os.kill(pid,signal.SIGTERM)
                        except OSError:pass
            with self.store.connect() as db:db.execute('UPDATE crawls SET status="cancelled",stage="cancelled",updated_at=?,finished_at=?,worker_pid=NULL WHERE id=?',(timestamp(),timestamp(),crawl_id));self.store.activity(db,crawl_id,'info','Crawl cancelled by user.')
