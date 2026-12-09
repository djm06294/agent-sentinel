"""MCP 권한 판정 (명세 PR C-6): 쿼리 단위 판정, 연결 선택, 차단 응답, 도구 목록."""
import json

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
DBHUB_URL = 'http://dbhub:8080/mcp'
DBHUB_TOKEN = 'dbhub-secret'


@pytest.fixture
def engine():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    event.listen(engine, 'connect', lambda conn, _: conn.execute('PRAGMA foreign_keys=ON'))
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed(engine, *, token, level='READ_ONLY', all_tables=True, table_names=(), user_active=True):
    with Session(engine) as db:
        db.add(Agent(id='claude_code', name='Claude Code'))
        db.add(TargetServer(id='biz-pg', name='업무 DB', database=DATABASE))
        db.add(AgentUser(id='user-a', name='Tester', agent_ids=['claude_code'], is_active=user_active,
                         token_hash=tokens.hash_token(token),
                         token_expires_at=tokens.utc_now() + __import__('datetime').timedelta(days=30)))
        db.add(AccessPolicy(name='정책', permission_level=level, priority=100, all_users=False, user_ids=['user-a'],
                            all_agents=True, agent_ids=[], all_servers=True, server_ids=[],
                            all_schemas=True, schema_names=[], all_tables=all_tables,
                            table_names=list(table_names)))
        db.commit()


def make_client(engine, upstream_handler, max_body_bytes=256 * 1024):
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
    app = create_app(sessionmaker(bind=engine, expire_on_commit=False), DBHUB_URL, DBHUB_TOKEN, DATABASE,
                     upstream=upstream, max_body_bytes=max_body_bytes)
    return TestClient(app)


def call(name, arguments, rid=1):
    return {'jsonrpc': '2.0', 'id': rid, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}}


def sql(text, rid=1):
    return call('execute_sql', {'sql': text}, rid)


class Upstream:
    """DBHub 대역. 받은 요청을 기록하고, 도구 목록 요청에는 연결마다 만든 도구를 돌려준다."""

    def __init__(self):
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b'{}')
        self.calls.append(body)
        if body.get('method') == 'tools/list':
            tools = [{'name': n} for n in ('execute_sql_biz_ro', 'search_objects_biz_ro', 'execute_sql_biz_rw',
                                           'other_tool')]
            return httpx.Response(200, json={'jsonrpc': '2.0', 'id': body['id'], 'result': {'tools': tools}},
                                  headers={'content-type': 'application/json'})
        return httpx.Response(200, json={'jsonrpc': '2.0', 'id': body.get('id'), 'result': {'ok': True}},
                              headers={'content-type': 'application/json'})


def post(client, token, body, agent='claude_code', headers=None):
    h = {'Authorization': f'Bearer {token}'}
    if agent is not None:
        h['X-Agent-Id'] = agent
    return client.post('/mcp', json=body, headers={**h, **(headers or {})}) if not isinstance(body, bytes) \
        else client.post('/mcp', content=body, headers={**h, 'content-type': 'application/json', **(headers or {})})


def denial(response):
    result = response.json()['result']
    assert result['isError'] is True
    return result['_meta']['agent-sentinel/denial']


def tool_name(upstream):
    return upstream.calls[-1]['params']['name']


def test_select_goes_to_read_connection_with_arguments_unchanged(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    up = Upstream()
    r = post(make_client(engine, up), token, sql('SELECT * FROM employees'))
    assert r.status_code == 200 and r.json()['result'] == {'ok': True}
    assert tool_name(up) == 'execute_sql_biz_ro'
    assert up.calls[-1]['params']['arguments'] == {'sql': 'SELECT * FROM employees'}


def test_update_goes_to_write_connection(engine):
    token = tokens.generate_token()
    seed(engine, token=token, level='READ_WRITE')
    up = Upstream()
    r = post(make_client(engine, up), token, sql("UPDATE tasks SET status = '완료' WHERE task_id = 3001"))
    assert r.status_code == 200 and tool_name(up) == 'execute_sql_biz_rw'


def test_insufficient_permission_is_refused_without_calling_dbhub(engine):
    token = tokens.generate_token()
    seed(engine, token=token, level='READ_ONLY')
    up = Upstream()
    r = post(make_client(engine, up), token, sql('UPDATE tasks SET status = 1'))
    meta = denial(r)
    assert r.status_code == 200 and meta['reason'] == 'INSUFFICIENT_PERMISSION'
    assert meta['table'] == 'public.tasks' and meta['required_level'] == 'READ_WRITE'
    assert meta['granted_level'] == 'READ_ONLY' and meta['policy_name'] == '정책'
    assert up.calls == []
    text = r.json()['result']['content'][0]['text']
    assert text.startswith('[Agent Sentinel 차단]') and 'INSUFFICIENT_PERMISSION' in text
    assert 'UPDATE tasks' not in text  # SQL 원문은 응답에 넣지 않는다


@pytest.mark.parametrize('sql_text,reason', [
    ('GRANT SELECT ON tasks TO x', 'ACTION_NOT_ALLOWED'),
    ('COPY tasks TO STDOUT', 'ACTION_NOT_ALLOWED'),
    ('SET search_path = evil', 'ACTION_NOT_ALLOWED'),
    ('SELEC * FORM x', 'SQL_UNPARSABLE'),
    ('TRUNCATE tasks', 'DDL_DISABLED'),
])
def test_blocked_kinds_have_their_reasons(engine, sql_text, reason):
    token = tokens.generate_token()
    seed(engine, token=token, level='ADMIN')
    up = Upstream()
    r = post(make_client(engine, up), token, sql(sql_text))
    assert denial(r)['reason'] == reason and up.calls == []


def test_tools_list_shows_only_two_tools_json(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    r = post(make_client(engine, Upstream()), token, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
    names = [t['name'] for t in r.json()['result']['tools']]
    assert names == ['execute_sql', 'search_objects']


def test_tools_list_is_rewritten_in_sse_too(engine):
    token = tokens.generate_token()
    seed(engine, token=token)

    def sse(request: httpx.Request) -> httpx.Response:
        tools = [{'name': 'execute_sql_biz_rw'}, {'name': 'execute_sql_biz_ro'}, {'name': 'search_objects_biz_ro'}]
        data = json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'tools': tools}})
        return httpx.Response(200, content=f'event: message\ndata: {data}\n\n'.encode(),
                              headers={'content-type': 'text/event-stream'})

    r = post(make_client(engine, sse), token, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
    line = [x for x in r.text.split('\n') if x.startswith('data:')][0]
    names = [t['name'] for t in json.loads(line[5:])['result']['tools']]
    assert names == ['execute_sql', 'search_objects']


def test_initialize_passes_even_without_any_table_policy(engine):
    token = tokens.generate_token()
    seed(engine, token=token, level='NO_ACCESS')
    up = Upstream()
    init = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}
    r = post(make_client(engine, up), token, init)
    assert r.status_code == 200 and up.calls[-1]['method'] == 'initialize'


def test_missing_agent_header_is_unknown_agent_403(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    up = Upstream()
    r = post(make_client(engine, up), token, sql('SELECT 1'), agent=None)
    assert r.status_code == 403 and r.json()['reason'] == 'UNKNOWN_AGENT' and up.calls == []


def test_unknown_tool_is_refused(engine):
    token = tokens.generate_token()
    seed(engine, token=token, level='ADMIN')
    up = Upstream()
    r = post(make_client(engine, up), token, call('drop_everything', {}))
    assert denial(r)['reason'] == 'UNKNOWN_TOOL' and up.calls == []


def test_batch_and_broken_json_are_json_rpc_errors(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    up = Upstream()
    client = make_client(engine, up)
    r = post(client, token, [sql('SELECT 1', 1), sql('SELECT 2', 2)])
    assert r.json()['error']['code'] == -32600
    r = post(client, token, b'{not json')
    assert r.json()['error']['code'] == -32700
    assert up.calls == []


def test_oversized_body_is_413(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    client = make_client(engine, Upstream(), max_body_bytes=200)
    r = post(client, token, sql('SELECT ' + 'a' * 500))
    assert r.status_code == 413


def test_policy_change_applies_to_the_next_request(engine):
    token = tokens.generate_token()
    seed(engine, token=token, level='READ_ONLY')
    up = Upstream()
    client = make_client(engine, up)
    assert post(client, token, sql('SELECT 1')).json()['result'] == {'ok': True}
    with Session(engine) as db:
        db.query(AccessPolicy).one().permission_level = 'NO_ACCESS'
        db.commit()
    assert denial(post(client, token, sql('SELECT 1')))['reason'] == 'TABLE_NO_ACCESS'


def test_search_objects_uses_read_connection(engine):
    token = tokens.generate_token()
    seed(engine, token=token)
    up = Upstream()
    r = post(make_client(engine, up), token, call('search_objects', {'pattern': 'tasks'}))
    assert r.status_code == 200 and tool_name(up) == 'search_objects_biz_ro'


def test_identity_failure_on_tool_call_is_403(engine):
    token = tokens.generate_token()
    seed(engine, token=token, user_active=False)
    up = Upstream()
    r = post(make_client(engine, up), token, sql('SELECT 1'))
    assert r.status_code == 403 and r.json()['reason'] == 'USER_INACTIVE' and up.calls == []
