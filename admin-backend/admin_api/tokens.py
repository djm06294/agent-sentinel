"""사용자 토큰과 등록 코드 (docs/BUSINESS_DB_ACCESS.md 4절).

- 토큰 원문은 발급 응답에서 한 번만 보여 주고 저장하지 않는다. DB에는 SHA-256 해시와 만료 시각만 둔다.
- 등록 코드(enr_...)는 1회용이고 10분 안에만 쓸 수 있다. 사용자는 코드를 등록 문자열(ENR-...)로 받아
  에이전트에게 전하고, 에이전트가 게이트에 보내면 토큰을 받아 PC 파일에 저장한다.
"""
import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

TOKEN_PREFIX = 'sat_'  # 형식 확인용 접두어 (유출 시 검색으로 찾기 쉽게)
ENROLL_CODE_PREFIX = 'enr_'
ENROLLMENT_PREFIX = 'ENR-'  # 등록 문자열: ENR- + base64url({"v":1,"g":게이트 주소,"c":등록 코드})
TOKEN_DAYS_DEFAULT = 90
TOKEN_DAYS_MAX = 365
ENROLL_CODE_TTL = timedelta(minutes=10)


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def generate_enroll_code() -> str:
    return ENROLL_CODE_PREFIX + secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def token_matches(token: str, stored_hash: str | None) -> bool:
    """원문 토큰이 저장된 해시와 같은지 비교한다 (시간이 같은 비교)."""
    if not stored_hash or not token.startswith(TOKEN_PREFIX):
        return False
    return hmac.compare_digest(hash_token(token), stored_hash)


def as_utc(value: datetime) -> datetime:
    """SQLite는 시간대를 버리므로, 시간대가 없는 값은 UTC로 본다."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def is_expired(expires_at: datetime | None, now: datetime) -> bool:
    """만료 시각이 없거나 지났으면 만료다."""
    return expires_at is None or as_utc(expires_at) <= now


def encode_enrollment(gate_url: str, code: str) -> str:
    payload = json.dumps({'v': 1, 'g': gate_url, 'c': code}, separators=(',', ':')).encode('utf-8')
    return ENROLLMENT_PREFIX + base64.urlsafe_b64encode(payload).decode('ascii').rstrip('=')


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
