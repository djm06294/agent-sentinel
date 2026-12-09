"""POST /logs: 사용자 토큰으로 확인한 뒤 행동 로그를 log-api로 넘긴다 (정책 판단은 하지 않는다)."""
import json

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from access_gate.app import create_app
from admin_api import tokens
from admin_api.models import Agent, AgentUser, Base

DATABASE = 'enterprise_db'
LOG_URL = 'http://log-api:8000/api/v1/logs'


@pytest.fixture
def engine():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    event.listen(engine, 'connect', lambda conn, _: conn.execute('PRAGMA foreign_keys=ON'))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed(engine, *, token, user_active=True):
    with Session(engine) as db:
        db.add(Agent(id='claude_code', name='Claude Code'))
        db.add(AgentUser(id='user-a', name='김주영', agent_ids=['claude_code'],
                         token_hash=tokens.hash_token(token),
                         token_expires_at=tokens.utc_now() + timedelta(days=30), is_active=user_active))
        db.commit()


def make_client(engine, log_handler):
    log_upstream = httpx.AsyncClient(transport=httpx.MockTransport(log_handler))
    app = create_app(sessionmaker(bind=engine, expire_on_commit=False), 'http://dbhub:8080/mcp',
                     'dbhub-secret', DATABASE, log_api_url=LOG_URL, log_upstream=log_upstream)
    return TestClient(app)


def event_body(**overrides):
    body = {'timestamp': '2026-12-09T08:00:00Z', 'user_id': 'local-user', 'agent_id': 'claude_code',
            'session_id': 's1', 'request_id': '00000000-0000-4000-8000-000000000001', 'sequence_no': 0,
            'tool_name': 'execute_sql', 'action': 'read', 'resource': 'mcp:dbhub', 'status': 'success',
            'duration_ms': 5, 'error_code': None, 'metadata': {'transport': 'stdio'}}
    body.update(overrides)
    return body


def created(request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={'data': {'log_id': 'x'}}, headers={'content-type': 'application/json'})


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def test_without_valid_token_nothing_is_forwarded(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or created(r))

    assert client.post('/logs', json=event_body()).status_code == 401
    assert client.post('/logs', json=event_body(), headers=auth('sat_wrong')).status_code == 401
    assert client.post('/logs', json=event_body(), headers={'Authorization': 'Basic xyz'}).status_code == 401
    assert calls == []


def test_revoked_token_is_rejected(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    with Session(engine) as db:
        db.get(AgentUser, 'user-a').token_hash = None
        db.commit()
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or created(r))
    assert client.post('/logs', json=event_body(), headers=auth(token)).status_code == 401
    assert calls == []


def test_inactive_user_is_forbidden(engine):
    token = tokens.generate_token()
    seed(engine, token=token, user_active=False)
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or created(r))
    response = client.post('/logs', json=event_body(), headers=auth(token))
    assert response.status_code == 403
    assert calls == []


def test_valid_token_forwards_event_with_user_id_from_token(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return created(request)

    client = make_client(engine, handler)
    # 클라이언트가 다른 사람 이름을 넣어도 토큰의 사용자(user-a)로 바뀌어야 한다
    response = client.post('/logs', json=event_body(user_id='someone-else'), headers=auth(token))

    assert response.status_code == 201
    assert response.json()['data']['log_id'] == 'x'
    assert len(seen) == 1
    upstream = seen[0]
    assert str(upstream.url) == LOG_URL
    assert 'authorization' not in {k.lower() for k in upstream.headers}  # 사용자 토큰은 log-api로 가지 않는다
    sent = json.loads(upstream.content)
    assert sent['user_id'] == 'user-a'
    assert sent['action'] == 'read' and sent['sequence_no'] == 0


def test_upstream_validation_error_is_passed_through(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    client = make_client(engine, lambda r: httpx.Response(
        422, json={'detail': 'bad'}, headers={'content-type': 'application/json'}))
    response = client.post('/logs', json=event_body(), headers=auth(token))
    assert response.status_code == 422


def test_log_api_unreachable_returns_503_so_gateway_retries(engine):
    token = tokens.generate_token()
    seed(engine, token=token)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('refused', request=request)

    client = make_client(engine, down)
    assert client.post('/logs', json=event_body(), headers=auth(token)).status_code == 503


def test_oversized_or_non_object_body_is_rejected_before_forwarding(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or created(r))

    big = event_body(metadata={'x': 'a' * 20000})
    assert client.post('/logs', json=big, headers=auth(token)).status_code == 413
    assert client.post('/logs', content=b'[1,2]', headers={**auth(token), 'content-type': 'application/json'}).status_code == 422
    assert client.post('/logs', content=b'not json', headers={**auth(token), 'content-type': 'application/json'}).status_code == 422
    assert calls == []
