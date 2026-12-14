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

def document_storage_path(database_path=None):
    if os.environ.get('WEBMAP_DOCUMENT_STORAGE'):
        return DOCUMENT_STORAGE_PATH
    return (Path(database_path).resolve().parent if database_path else BASE_DIR) / 'document_storage'
