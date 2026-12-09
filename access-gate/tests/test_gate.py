from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from access_gate.app import create_app
from admin_api import tokens
from admin_api.models import AccessPolicy, Agent, AgentUser, Base, TargetServer

DATABASE = 'enterprise_db'
DBHUB_TOKEN = 'dbhub-secret'
DBHUB_URL = 'http://dbhub:8080/mcp'


@pytest.fixture
def engine():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    event.listen(engine, 'connect', lambda conn, _: conn.execute('PRAGMA foreign_keys=ON'))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed(engine, *, token, user_active=True, policy_level='READ_ONLY', policy_on=True):
    """사용자 1명(주영), 에이전트 1개, 업무 DB 서버 1대, 정책 1개."""
    with Session(engine) as db:
        db.add(Agent(id='claude_code', name='Claude Code'))
        db.add(TargetServer(id='biz-pg', name='업무 DB', database=DATABASE))
        db.add(AgentUser(id='user-a', name='김주영', agent_ids=['claude_code'],
                         token_hash=tokens.hash_token(token),
                         token_expires_at=tokens.utc_now() + timedelta(days=30), is_active=user_active))
        if policy_on:
            db.add(AccessPolicy(name='보안팀 업무 DB 허용', permission_level=policy_level, priority=100,
                                all_users=False, user_ids=['user-a'], all_agents=True, agent_ids=[],
                                all_servers=True, server_ids=[]))
        db.commit()


def make_client(engine, handler):
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(sessionmaker(bind=engine, expire_on_commit=False), DBHUB_URL, DBHUB_TOKEN,
                     DATABASE, upstream=upstream)
    return TestClient(app)


BODY = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
        'params': {'name': 'execute_sql', 'arguments': {'sql': 'SELECT 1'}}}


def ok_upstream(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={'jsonrpc': '2.0', 'id': 1, 'result': {}},
                          headers={'content-type': 'application/json', 'mcp-session-id': 's1',
                                   'x-internal': 'hidden'})


def test_missing_or_bad_token_is_rejected_before_policy(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or ok_upstream(r))

    assert client.post('/mcp', json=BODY).status_code == 401
    assert client.post('/mcp', json=BODY, headers={'Authorization': 'Bearer sat_wrong'}).status_code == 401
    assert client.post('/mcp', json=BODY, headers={'Authorization': 'Basic xyz'}).status_code == 401
    assert calls == []


def test_revoked_token_is_rejected(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    with Session(engine) as db:
        db.get(AgentUser, 'user-a').token_hash = None
        db.commit()
    client = make_client(engine, ok_upstream)
    assert client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}'}).status_code == 401


def test_inactive_user_is_forbidden(engine):
    token = tokens.generate_token()
    seed(engine, token=token, user_active=False)
    client = make_client(engine, ok_upstream)
    r = client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}'})
    assert r.status_code == 403 and r.json()['reason'] == 'USER_INACTIVE'


def test_no_matching_policy_is_a_tool_error_and_not_forwarded(engine):
    token = tokens.generate_token()
    seed(engine, token=token, policy_on=False)
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or ok_upstream(r))
    r = client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}', 'X-Agent-Id': 'claude_code'})
    assert r.status_code == 200 and r.json()['result']['isError'] is True
    assert r.json()['result']['_meta']['agent-sentinel/denial']['reason'] == 'NO_MATCHING_POLICY'
    assert calls == []


def test_deny_policy_is_a_tool_error_and_not_forwarded(engine):
    token = tokens.generate_token()
    seed(engine, token=token, policy_level='NO_ACCESS')
    calls = []
    client = make_client(engine, lambda r: calls.append(r) or ok_upstream(r))
    r = client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}', 'X-Agent-Id': 'claude_code'})
    assert r.status_code == 200 and r.json()['result']['isError'] is True and calls == []


def test_allowed_request_is_forwarded_with_gate_token(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen['url'] = str(request.url)
        seen['auth'] = request.headers.get('authorization')
        seen['session'] = request.headers.get('mcp-session-id')
        seen['body'] = request.content
        return ok_upstream(request)

    client = make_client(engine, handler)
    r = client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}',
                                                'Mcp-Session-Id': 'abc', 'X-Agent-Id': 'claude_code'})
    assert r.status_code == 200
    assert r.json()['result'] == {}
    assert b'"execute_sql_biz_ro"' in seen['body']  # 읽기 전용 연결로 보낸다
    assert seen['url'] == DBHUB_URL
    assert seen['auth'] == f'Bearer {DBHUB_TOKEN}'  # 사용자 토큰은 DBHub로 넘어가지 않는다
    assert seen['session'] == 'abc'
    assert token.encode() not in seen['body']
    assert r.headers.get('mcp-session-id') == 's1'
    assert 'x-internal' not in r.headers


def test_unassigned_agent_is_forbidden(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    client = make_client(engine, ok_upstream)
    r = client.post('/mcp', json=BODY, headers={'Authorization': f'Bearer {token}', 'X-Agent-Id': 'cursor'})
    assert r.status_code == 403
