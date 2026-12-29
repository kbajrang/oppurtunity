"""Optional SQLite cloud backup/restore using Supabase Storage REST API.

Keeps user accounts, crawls, opportunities, and research projects persistent
across ephemeral container restarts (e.g., Render Free Tier) without requiring
any third-party SDKs or rewriting SQLite FTS5 queries.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

logger = logging.getLogger('webmap.cloud_sync')

_sync_lock = threading.Lock()
_pending_timer: threading.Timer | None = None
_DEBOUNCE_SECONDS = 8.0


def _config() -> tuple[str, str, str, str] | None:
    url = os.environ.get('SUPABASE_URL', '').strip().rstrip('/')
    key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY', '').strip()
    if not url or not key:
        return None
    bucket = os.environ.get('SUPABASE_BUCKET', 'webmap-backups').strip() or 'webmap-backups'
    object_name = os.environ.get('SUPABASE_DB_OBJECT', 'webmap.sqlite3').strip() or 'webmap.sqlite3'
    return url, key, bucket, object_name


def is_configured() -> bool:
    return _config() is not None


def _object_url(url: str, bucket: str, object_name: str) -> str:
    return f'{url}/storage/v1/object/{bucket}/{object_name}'


def restore_if_configured(db_path: str | Path) -> bool:
    cfg = _config()
    if not cfg:
        return False
    url, key, bucket, object_name = cfg
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        _object_url(url, bucket, object_name),
        headers={'Authorization': f'Bearer {key}', 'apikey': key},
        method='GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        if not data.startswith(b'SQLite format 3\x00'):
            logger.warning('Remote backup object is not a valid SQLite file; skipping restore.')
            return False
        tmp_path = target.with_suffix('.sqlite3.restore')
        tmp_path.write_bytes(data)
        tmp_path.replace(target)
        for suffix in ('-wal', '-shm'):
            sidecar = Path(str(target) + suffix)
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)
        logger.info('Restored SQLite database from Supabase Storage (%d bytes).', len(data))
        return True
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            logger.info('No existing cloud backup found (%s); starting fresh.', exc.code)
            return False
        logger.warning('Cloud restore failed with HTTP %s: %s', exc.code, exc.reason)
        return False
    except Exception as exc:
        logger.warning('Cloud restore failed: %s', exc)
        return False


def backup_now(db_path: str | Path) -> bool:
    cfg = _config()
    if not cfg:
        return False
    source_path = Path(db_path)
    if not source_path.exists():
        return False
    url, key, bucket, object_name = cfg
    tmp_file = None
    try:
        with tempfile.NamedTemporaryFile(suffix='.sqlite3', delete=False) as handle:
            tmp_file = Path(handle.name)
        src = sqlite3.connect(str(source_path), timeout=30)
        dst = sqlite3.connect(str(tmp_file))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        payload = tmp_file.read_bytes()
        req = urllib.request.Request(
            _object_url(url, bucket, object_name),
            data=payload,
            headers={
                'Authorization': f'Bearer {key}',
                'apikey': key,
                'Content-Type': 'application/octet-stream',
                'x-upsert': 'true',
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            if resp.status in (200, 201):
                logger.info('Backed up SQLite database to Supabase Storage (%d bytes).', len(payload))
                return True
        return False
    except Exception as exc:
        logger.warning('Cloud backup failed: %s', exc)
        return False
    finally:
        if tmp_file and tmp_file.exists():
            tmp_file.unlink(missing_ok=True)


def schedule_backup(db_path: str | Path) -> None:
    if not is_configured():
        return
    global _pending_timer
    with _sync_lock:
        if _pending_timer is not None and _pending_timer.is_alive():
            return
        timer = threading.Timer(_DEBOUNCE_SECONDS, backup_now, args=(str(db_path),))
        timer.daemon = True
        timer.start()
        _pending_timer = timer
