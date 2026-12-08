"""사용자 토큰 생성과 검증용 해시 (docs/BUSINESS_DB_ACCESS.md 4절).

- 토큰 원문은 발급 응답에서 한 번만 보여 주고 저장하지 않는다.
- DB에는 SHA-256 해시만 둔다 (agent_user.token_hash).
"""
import hashlib
import hmac
import secrets

TOKEN_PREFIX = 'sat_'  # 형식 확인용 접두어 (유출 시 검색으로 찾기 쉽게)


def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def token_matches(token: str, stored_hash: str | None) -> bool:
    """원문 토큰이 저장된 해시와 같은지 비교한다 (시간이 같은 비교)."""
    if not stored_hash or not token.startswith(TOKEN_PREFIX):
        return False
    return hmac.compare_digest(hash_token(token), stored_hash)
