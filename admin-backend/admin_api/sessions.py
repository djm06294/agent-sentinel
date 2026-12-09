"""첫 화면 로그인용 서명 쿠키.

관리자: 아이디·비밀번호(bcrypt 해시, caddy hash-password 결과)를 확인하고 쿠키를 준다. Caddy가 관리 API·로그 API 앞에서
/api/admin/session으로 이 쿠키를 확인한다 (forward_auth).
사용자: 사용자 ID·이름·부서가 등록한 값과 같으면 쿠키를 준다. 이 쿠키로는 본인 정보와 토큰 상태만 볼 수 있다.

쿠키 값 = base64url(종류:주체:만료시각) + "." + HMAC-SHA256. 서버에는 세션을 저장하지 않는다.
"""
import base64
import hashlib
import hmac
import secrets
import time

import bcrypt

from admin_api.config import get_settings

ADMIN_COOKIE = 'sentinel_admin'
USER_COOKIE = 'sentinel_user'
# 서명 키를 설정하지 않으면 프로세스마다 새로 만든다 (재시작하면 모두 다시 로그인)
_fallback_secret = secrets.token_bytes(32)


def _secret() -> bytes:
    configured = get_settings().session_secret.get_secret_value()
    return configured.encode() if configured else _fallback_secret


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def sign(kind: str, subject: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + get_settings().session_hours * 3600)
    payload = _b64(f'{kind}:{subject}:{expires}'.encode())
    mac = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f'{payload}.{mac}'


def verify(kind: str, value: str | None, now: float | None = None) -> str | None:
    """올바른 서명이고 만료 전이며 종류가 맞으면 주체(관리자 이름·사용자 ID)를 돌려준다."""
    if not value or '.' not in value:
        return None
    payload, mac = value.rsplit('.', 1)
    expected = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(mac, expected):
        return None
    try:
        got_kind, subject, expires = _unb64(payload).decode().rsplit(':', 2)
        if got_kind != kind or int(expires) < (now or time.time()):
            return None
    except ValueError:
        return None
    return subject


def check_admin_password(username: str, password: str) -> bool:
    settings = get_settings()
    stored = settings.console_password_hash.get_secret_value().encode()
    # 아이디가 틀려도 같은 시간이 걸리도록 비밀번호 확인은 항상 한다
    try:
        password_ok = bcrypt.checkpw(password.encode(), stored)
    except ValueError:
        password_ok = False
    return hmac.compare_digest(username.encode(), settings.console_user.encode()) and password_ok
