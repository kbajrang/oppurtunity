from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parents[1]
DATABASE_PATH = Path(os.environ.get('WEBMAP_DB_PATH', BASE_DIR / 'webmap.sqlite3'))
USER_AGENT = os.environ.get('WEBMAP_USER_AGENT', 'WebMapBot/0.1 (+local website discovery; respects robots.txt)')
REQUEST_DELAY = float(os.environ.get('WEBMAP_REQUEST_DELAY', '1.0'))
CONCURRENT_REQUESTS = int(os.environ.get('WEBMAP_CONCURRENT_REQUESTS', '4'))
REQUEST_TIMEOUT = int(os.environ.get('WEBMAP_REQUEST_TIMEOUT', '20'))
MAX_DOWNLOAD_BYTES = int(os.environ.get('WEBMAP_MAX_DOWNLOAD_BYTES', str(100 * 1024 * 1024)))
MAX_RETRIES = int(os.environ.get('WEBMAP_MAX_RETRIES', '2'))
DOCUMENT_STORAGE_PATH = Path(os.environ.get('WEBMAP_DOCUMENT_STORAGE', BASE_DIR / 'document_storage')).resolve()

# Low-memory guards for small hosts (e.g. 512 MB free tiers). All are opt-in via env vars.
DISABLE_BROWSER = os.environ.get('WEBMAP_DISABLE_BROWSER', '0') == '1'
MAX_ACTIVE_CRAWLS = int(os.environ.get('WEBMAP_MAX_ACTIVE_CRAWLS', '0'))  # 0 = unlimited
MAX_PAGES_CAP = int(os.environ.get('WEBMAP_MAX_PAGES_CAP', '0'))  # 0 = no cap
MAX_DOCUMENT_BYTES_CAP = int(os.environ.get('WEBMAP_MAX_DOCUMENT_BYTES_CAP', '0'))  # 0 = no cap
DISABLE_OCR = os.environ.get('WEBMAP_DISABLE_OCR', '0') == '1'
MEMUSAGE_LIMIT_MB = int(os.environ.get('WEBMAP_MEMUSAGE_LIMIT_MB', '0'))  # 0 = Scrapy default (off)

def document_storage_path(database_path=None):
    if os.environ.get('WEBMAP_DOCUMENT_STORAGE'):
        return DOCUMENT_STORAGE_PATH
    return (Path(database_path).resolve().parent if database_path else BASE_DIR) / 'document_storage'
