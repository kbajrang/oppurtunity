import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import Request

from backend.app import auth, main as app_main
from backend.app.database import cloud_sync
from backend.app.database.store import Store


def _make_request(path: str, method: str = 'GET', token: str = '') -> Request:
    headers = []
    if token:
        headers.append((b'authorization', f'Bearer {token}'.encode('ascii')))
    scope = {
        'type': 'http',
        'asgi': {'version': '3.0'},
        'http_version': '1.1',
        'method': method,
        'scheme': 'https',
        'path': path,
        'raw_path': path.encode('ascii'),
        'query_string': b'',
        'headers': headers,
        'server': ('webmap-backend.example.com', 443),
    }
    return Request(scope)


class OAuthAndPersistenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / 'test.sqlite3'
        self.store = Store(self.db_path)
        self._orig_store = app_main.store
        self._orig_scheduler_store = app_main.scheduler.store
        app_main.store = self.store
        app_main.scheduler.store = self.store

    def tearDown(self):
        app_main.store = self._orig_store
        app_main.scheduler.store = self._orig_scheduler_store
        self._tmp.cleanup()

    def test_session_token_state_and_exchange_code_lifecycle(self):
        with mock.patch.dict(os.environ, {'WEBMAP_AUTH_SECRET': 'unit-test-secret'}):
            token = auth.create_session_token(42, 'alice@example.com')
            payload = auth.verify_session_token(token)
            self.assertIsNotNone(payload)
            self.assertEqual(payload['uid'], 42)
            self.assertEqual(payload['email'], 'alice@example.com')
            self.assertIsNone(auth.verify_session_token(token + 'tampered'))

            state = auth.create_oauth_state()
            self.assertTrue(auth.verify_oauth_state(state))
            self.assertFalse(auth.verify_oauth_state(state + 'bad'))

            code = auth.issue_exchange_code(42, 'alice@example.com')
            first = auth.consume_exchange_code(code)
            self.assertEqual(first['uid'], 42)
            self.assertIsNone(auth.consume_exchange_code(code))

    def test_oauth_middleware_enforces_auth_and_isolates_user_crawls_and_stats(self):
        env = {
            'GOOGLE_CLIENT_ID': 'test-client-id',
            'GOOGLE_CLIENT_SECRET': 'test-client-secret',
            'WEBMAP_AUTH_SECRET': 'unit-test-secret-2',
        }
        with mock.patch.dict(os.environ, env):
            alice = self.store.upsert_google_user('alice@example.com', 'sub-alice', 'Alice', None)
            bob = self.store.upsert_google_user('bob@example.com', 'sub-bob', 'Bob', None)
            self.store.create_crawl('crawl-alice', 'https://alice.example.org/', 'alice.example.org', {'maxPages': 5}, alice['id'])
            self.store.create_crawl('crawl-bob', 'https://bob.example.org/', 'bob.example.org', {'maxPages': 5}, bob['id'])

            alice_token = auth.create_session_token(alice['id'], alice['email'])
            bob_token = auth.create_session_token(bob['id'], bob['email'])

            async def ok_next(req):
                from fastapi.responses import JSONResponse
                return JSONResponse({'ok': True, 'uid': getattr(req.state, 'user_id', None)})

            # Unauthenticated request to protected route returns 401
            resp_anon = asyncio.run(app_main.auth_middleware(_make_request('/api/crawls'), ok_next))
            self.assertEqual(resp_anon.status_code, 401)

            # Public health stays accessible
            resp_health = asyncio.run(app_main.auth_middleware(_make_request('/api/health'), ok_next))
            self.assertEqual(resp_health.status_code, 200)

            # auth/me reports auth_required=True and user info when signed in
            me_anon = app_main.auth_me(_make_request('/api/auth/me'))
            self.assertTrue(me_anon['auth_required'])
            self.assertFalse(me_anon['authenticated'])

            me_alice = app_main.auth_me(_make_request('/api/auth/me', token=alice_token))
            self.assertTrue(me_alice['authenticated'])
            self.assertEqual(me_alice['user']['email'], 'alice@example.com')

            # Alice cannot access Bob's crawl through middleware
            resp_bob_by_alice = asyncio.run(app_main.auth_middleware(_make_request('/api/crawls/crawl-bob', token=alice_token), ok_next))
            self.assertEqual(resp_bob_by_alice.status_code, 404)

            # Alice can access her own crawl
            req_alice = _make_request('/api/crawls', token=alice_token)
            resp_alice = asyncio.run(app_main.auth_middleware(req_alice, ok_next))
            self.assertEqual(resp_alice.status_code, 200)
            self.assertEqual(json.loads(resp_alice.body)['uid'], alice['id'])

            # Alice sees only her own crawl and stats
            alice_crawls = app_main.recent_crawls(100, req_alice)['items']
            self.assertEqual([c['id'] for c in alice_crawls], ['crawl-alice'])
            alice_stats = app_main.actual_statistics(req_alice)
            self.assertEqual(alice_stats['websites'], 1)

            # Bob sees only his own crawl
            req_bob = _make_request('/api/crawls', token=bob_token)
            asyncio.run(app_main.auth_middleware(req_bob, ok_next))
            bob_crawls = app_main.recent_crawls(100, req_bob)['items']
            self.assertEqual([c['id'] for c in bob_crawls], ['crawl-bob'])

    def test_cloud_sync_backup_and_restore_roundtrip(self):
        storage: dict[str, bytes] = {}

        class FakeResp:
            def __init__(self, data: bytes = b'', status: int = 200):
                self._data = data
                self.status = status

            def read(self):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=30):
            if req.get_method() == 'POST':
                storage['db'] = req.data
                return FakeResp(b'{"Key":"webmap.sqlite3"}', 200)
            return FakeResp(storage['db'], 200)

        self.store.upsert_google_user('persist@example.com', 'sub-persist', 'Persist User', None)
        env = {'SUPABASE_URL': 'https://demo.supabase.co', 'SUPABASE_SERVICE_ROLE_KEY': 'service-role-key'}
        with mock.patch.dict(os.environ, env), mock.patch('urllib.request.urlopen', side_effect=fake_urlopen):
            self.assertTrue(cloud_sync.backup_now(self.db_path))
            self.assertIn('db', storage)
            restored_path = Path(self._tmp.name) / 'restored.sqlite3'
            self.assertTrue(cloud_sync.restore_if_configured(restored_path))
            restored_store = Store(restored_path)
            with restored_store.connect() as db:
                row = db.execute("SELECT email, name FROM users WHERE google_sub='sub-persist'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row['email'], 'persist@example.com')


if __name__ == '__main__':
    unittest.main()
