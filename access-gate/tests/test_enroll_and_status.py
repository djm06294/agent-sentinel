"""토큰 사유(401 reason), 만료, 상태 조회(GET /token), 등록 코드(POST /enroll)."""
import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from access_gate.app import create_app
from admin_api import tokens
from admin_api.models import AgentUser, Base, EnrollmentCode

DATABASE = 'enterprise_db'
LOG_URL = 'http://log-api:8000/api/v1/logs'


@pytest.fixture
def engine():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    event.listen(engine, 'connect', lambda conn, _: conn.execute('PRAGMA foreign_keys=ON'))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def make_client(engine, log_handler=None):
    log_upstream = httpx.AsyncClient(transport=httpx.MockTransport(log_handler or created))
    app = create_app(sessionmaker(bind=engine, expire_on_commit=False), 'http://dbhub:8080/mcp',
                     'dbhub-secret', DATABASE, log_api_url=LOG_URL, log_upstream=log_upstream)
    return TestClient(app)


def created(request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={'data': {'log_id': 'x'}}, headers={'content-type': 'application/json'})


def seed_user(engine, *, token=None, expires_in=timedelta(days=30), active=True, uid='user-a'):
    with Session(engine) as db:
        db.add(AgentUser(id=uid, name='김주영', agent_ids=['claude_code'], is_active=active,
                         token_hash=tokens.hash_token(token) if token else None,
                         token_expires_at=(tokens.utc_now() + expires_in) if token else None))
        db.commit()


def event_body():
    return {'timestamp': '2026-12-09T08:00:00Z', 'user_id': 'local-user', 'agent_id': 'claude_code',
            'session_id': 's1', 'request_id': '00000000-0000-4000-8000-000000000001', 'sequence_no': 0,
            'tool_name': 'execute_sql', 'action': 'read', 'resource': 'mcp:dbhub', 'status': 'success',
            'duration_ms': 5, 'error_code': None, 'metadata': {'transport': 'stdio'}}


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def code_row(engine, code, *, expires_in=timedelta(minutes=10), used=False, uid='user-a', days=30):
    with Session(engine) as db:
        db.add(EnrollmentCode(user_id=uid, code_hash=tokens.hash_token(code), token_days=days,
                              expires_at=tokens.utc_now() + expires_in,
                              used_at=tokens.utc_now() if used else None))
        db.commit()


# ── 401 사유 ─────────────────────────────────────────────

def test_reasons_for_missing_invalid_and_expired_tokens(engine):
    expired = tokens.generate_token()
    seed_user(engine, token=expired, expires_in=-timedelta(minutes=5))
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or created(r))

    missing = client.post('/logs', json=event_body())
    assert missing.json()['reason'] == 'TOKEN_MISSING'
    invalid = client.post('/logs', json=event_body(), headers=auth('sat_wrong'))
    assert invalid.json()['reason'] == 'TOKEN_INVALID'
    gone = client.post('/logs', json=event_body(), headers={'Authorization': 'Basic xyz'})
    assert gone.json()['reason'] == 'TOKEN_MISSING'

    response = client.post('/logs', json=event_body(), headers=auth(expired))
    assert response.status_code == 401
    assert response.json()['reason'] == 'TOKEN_EXPIRED' and response.json()['expires_at']
    assert calls == []  # 만료된 토큰의 요청은 아무것도 전달하지 않는다


def test_expired_token_is_refused_on_mcp_too(engine):
    token = tokens.generate_token()
    seed_user(engine, token=token, expires_in=-timedelta(days=1))
    client = make_client(engine)
    r = client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, headers=auth(token))
    assert r.status_code == 401 and r.json()['reason'] == 'TOKEN_EXPIRED'


# ── GET /token ───────────────────────────────────────────

def test_status_for_active_token_gives_expiry_and_days(engine):
    token = tokens.generate_token()
    seed_user(engine, token=token, expires_in=timedelta(days=12, hours=1))
    body = make_client(engine).get('/token', headers=auth(token)).json()
    assert body['user_id'] == 'user-a' and body['status'] == 'active'
    assert body['days_left'] == 12 and body['expires_at']
    assert token not in json.dumps(body)  # 토큰 값은 돌려주지 않는다


def test_status_for_expired_token_says_so_with_expiry(engine):
    token = tokens.generate_token()
    seed_user(engine, token=token, expires_in=-timedelta(hours=2))
    r = make_client(engine).get('/token', headers=auth(token))
    assert r.status_code == 401 and r.json()['reason'] == 'TOKEN_EXPIRED' and r.json()['expires_at']


def test_status_for_inactive_user_and_missing_token(engine):
    token = tokens.generate_token()
    seed_user(engine, token=token, active=False)
    client = make_client(engine)
    r = client.get('/token', headers=auth(token))
    assert r.status_code == 403 and r.json()['reason'] == 'USER_INACTIVE'
    assert client.get('/token').json()['reason'] == 'TOKEN_MISSING'


# ── POST /enroll ─────────────────────────────────────────

def test_enroll_turns_code_into_token_once(engine):
    seed_user(engine)
    code = tokens.generate_enroll_code()
    code_row(engine, code, days=45)
    client = make_client(engine)

    r = client.post('/enroll', json={'code': code})
    assert r.status_code == 201
    body = r.json()
    assert body['token'].startswith('sat_') and body['user_id'] == 'user-a'
    days_left = (tokens.as_utc(datetime.fromisoformat(body['expires_at'])) - tokens.utc_now()).total_seconds() / 86400
    assert 44 < days_left <= 45

    # 발급된 토큰으로 로그 경로가 열린다 (사용자 ID는 토큰의 사용자로 바뀐다)
    logs = client.post('/logs', json=event_body(), headers=auth(body['token']))
    assert logs.status_code == 201
    # 같은 코드는 다시 쓸 수 없다
    again = client.post('/enroll', json={'code': code})
    assert again.status_code == 401 and again.json()['reason'] == 'ENROLL_CODE_INVALID'


def test_enroll_replaces_previous_token(engine):
    old = tokens.generate_token()
    seed_user(engine, token=old)
    code = tokens.generate_enroll_code()
    code_row(engine, code)
    client = make_client(engine)
    assert client.post('/enroll', json={'code': code}).status_code == 201
    assert client.get('/token', headers=auth(old)).json()['reason'] == 'TOKEN_INVALID'


def test_enroll_rejects_expired_unknown_and_bad_requests(engine):
    seed_user(engine)
    expired = tokens.generate_enroll_code()
    code_row(engine, expired, expires_in=-timedelta(seconds=1))
    client = make_client(engine)

    r = client.post('/enroll', json={'code': expired})
    assert r.status_code == 401 and r.json()['reason'] == 'ENROLL_CODE_EXPIRED'
    unknown = client.post('/enroll', json={'code': tokens.generate_enroll_code()})
    assert unknown.status_code == 401 and unknown.json()['reason'] == 'ENROLL_CODE_INVALID'
    assert client.post('/enroll', json={'code': 'sat_not_a_code'}).status_code == 422
    assert client.post('/enroll', content=b'not json').status_code == 422
    assert client.post('/enroll', content=b'x' * 2000).status_code == 413


def test_enroll_for_inactive_user_is_refused_and_code_is_kept(engine):
    seed_user(engine, active=False)
    code = tokens.generate_enroll_code()
    code_row(engine, code)
    client = make_client(engine)
    r = client.post('/enroll', json={'code': code})
    assert r.status_code == 403 and r.json()['reason'] == 'USER_INACTIVE'
    with Session(engine) as db:
        assert db.query(EnrollmentCode).one().used_at is None
