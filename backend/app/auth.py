"""Google OAuth 2.0 and HMAC-signed session token helpers (stdlib-only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
STATE_TTL_SECONDS = 10 * 60
EXCHANGE_TTL_SECONDS = 60

_fallback_secret = secrets.token_urlsafe(32)
_exchange_lock = threading.Lock()
_exchange_codes: dict[str, dict[str, Any]] = {}


def _auth_secret() -> bytes:
    secret = os.environ.get('WEBMAP_AUTH_SECRET', '').strip()
    return (secret or _fallback_secret).encode('utf-8')


def google_client_id() -> str:
    return os.environ.get('GOOGLE_CLIENT_ID', '').strip()


def google_client_secret() -> str:
    return os.environ.get('GOOGLE_CLIENT_SECRET', '').strip()


def oauth_enabled() -> bool:
    return bool(google_client_id() and google_client_secret())


def frontend_url() -> str:
    return os.environ.get('WEBMAP_FRONTEND_URL', 'http://localhost:5173').strip().rstrip('/')


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _b64_decode(value: str) -> bytes:
    padding = '=' * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(payload: dict[str, Any]) -> str:
    body = _b64_encode(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    sig = _b64_encode(hmac.new(_auth_secret(), body.encode('ascii'), hashlib.sha256).digest())
    return f'{body}.{sig}'


def _verify(token: str) -> Optional[dict[str, Any]]:
    if not token or '.' not in token:
        return None
    body, sig = token.split('.', 1)
    expected = _b64_encode(hmac.new(_auth_secret(), body.encode('ascii'), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64_decode(body).decode('utf-8'))
    except Exception:
        return None
    if not isinstance(payload, dict) or int(payload.get('exp', 0)) < int(time.time()):
        return None
    return payload


def create_session_token(user_id: int, email: str) -> str:
    return _sign({
        'typ': 'session',
        'uid': int(user_id),
        'email': email,
        'exp': int(time.time()) + SESSION_TTL_SECONDS,
    })


def verify_session_token(token: str) -> Optional[dict[str, Any]]:
    payload = _verify(token)
    if not payload or payload.get('typ') != 'session' or not payload.get('uid'):
        return None
    return payload


def create_oauth_state() -> str:
    return _sign({
        'typ': 'oauth_state',
        'nonce': secrets.token_urlsafe(16),
        'exp': int(time.time()) + STATE_TTL_SECONDS,
    })


def verify_oauth_state(state: str) -> bool:
    payload = _verify(state)
    return bool(payload and payload.get('typ') == 'oauth_state')


def issue_exchange_code(user_id: int, email: str) -> str:
    now = time.time()
    code = secrets.token_urlsafe(32)
    with _exchange_lock:
        expired = [k for k, v in _exchange_codes.items() if v['exp'] < now]
        for k in expired:
            _exchange_codes.pop(k, None)
        _exchange_codes[code] = {'uid': int(user_id), 'email': email, 'exp': now + EXCHANGE_TTL_SECONDS}
    return code


def consume_exchange_code(code: str) -> Optional[dict[str, Any]]:
    now = time.time()
    with _exchange_lock:
        entry = _exchange_codes.pop(code, None)
    if not entry or entry['exp'] < now:
        return None
    return entry


def build_google_auth_url(redirect_uri: str, state: str) -> str:
    params = urllib.parse.urlencode({
        'client_id': google_client_id(),
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': state,
        'prompt': 'select_account',
    })
    return f'https://accounts.google.com/o/oauth2/v2/auth?{params}'


def exchange_google_code(code: str, redirect_uri: str) -> dict[str, Any]:
    body = urllib.parse.urlencode({
        'code': code,
        'client_id': google_client_id(),
        'client_secret': google_client_secret(),
        'redirect_uri': redirect_uri,
        'grant_type': 'authorization_code',
    }).encode('utf-8')
    token_req = urllib.request.Request(
        'https://oauth2.googleapis.com/token',
        data=body,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        method='POST',
    )
    with urllib.request.urlopen(token_req, timeout=15) as resp:
        token_data = json.loads(resp.read().decode('utf-8'))
    access_token = token_data.get('access_token')
    if not access_token:
        raise ValueError('Google OAuth did not return an access token.')
    profile_req = urllib.request.Request(
        'https://openidconnect.googleapis.com/v1/userinfo',
        headers={'Authorization': f'Bearer {access_token}'},
        method='GET',
    )
    with urllib.request.urlopen(profile_req, timeout=15) as resp:
        profile = json.loads(resp.read().decode('utf-8'))
    if not profile.get('email') or not profile.get('sub'):
        raise ValueError('Google profile response is missing email or subject ID.')
    return {
        'email': str(profile['email']).strip().lower(),
        'google_sub': str(profile['sub']).strip(),
        'name': str(profile.get('name') or profile['email'].split('@')[0]).strip(),
        'avatar_url': str(profile.get('picture') or '').strip() or None,
    }
