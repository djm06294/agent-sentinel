"""정책 엔진 (권한 고도화): 우선순위·수준·범위·테이블별 판정, 차단 사유, 허용 연결(ro/rw)."""
import pytest

from admin_api import policy_engine

REQ = {'user_id': 'user-a', 'agent_id': 'claude_code', 'database': 'mydb', 'session_id': 's1',
       'action': 'read', 'tables': [{'table': 'public.customers', 'kind': 'read'}]}


def policy(c, **kw):
    body = {'name': 'p', 'user_ids': ['user-a'], 'agent_ids': ['claude_code'], 'server_ids': ['biz-pg'],
            'permission_level': 'READ_ONLY', **kw}
    r = c.post('/api/policies', json=body)
    assert r.status_code == 201, r.text
    return r.json()['id']


def check(c, **kw):
    r = c.post('/api/policy/check', json={**REQ, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def sql_check(c, sql, **kw):
    return check(c, action='identity', tables=[], sql=sql, **kw)


def test_no_policy_is_default_deny(seeded):
    result = check(seeded)
    assert result['decision'] == 'DENY' and result['reason'] == 'TABLE_NOT_ALLOWED'
    assert result['table'] == 'public.customers' and result['policy_id'] is None


def test_identity_is_allowed_without_any_policy(seeded):
    assert check(seeded, action='identity', tables=[]) == {
        'decision': 'ALLOW', 'reason': None, 'message': None, 'policy_id': None, 'policy_name': None,
        'table': None, 'required_level': None, 'granted_level': None, 'route': None, 'action': 'identity',
        'tables': []}


def test_allow_read_only_for_all(seeded):
    pid = policy(seeded)
    result = check(seeded)
    assert result['decision'] == 'ALLOW' and result['policy_id'] == pid and result['route'] == 'ro'


def test_lowest_priority_number_decides(seeded):
    allow_id = policy(seeded, priority=1)
    policy(seeded, permission_level='NO_ACCESS', priority=9000)
    assert check(seeded)['policy_id'] == allow_id

    deny_id = policy(seeded, permission_level='NO_ACCESS', priority=0)
    result = check(seeded)
    assert result['reason'] == 'TABLE_NO_ACCESS' and result['policy_id'] == deny_id


def test_same_priority_lower_level_wins(seeded):
    policy(seeded, permission_level='READ_WRITE', priority=10, all_tables=True)
    low_id = policy(seeded, permission_level='READ_ONLY', priority=10)
    result = check(seeded, action='update', tables=[{'table': 'public.customers', 'kind': 'update'}])
    assert result['reason'] == 'INSUFFICIENT_PERMISSION' and result['policy_id'] == low_id


@pytest.mark.parametrize('kw', [
    {'all_users': True, 'user_ids': []},
    {'all_agents': True, 'agent_ids': []},
    {'all_servers': True, 'server_ids': []},
    {'user_ids': [], 'departments': ['연구개발팀']},
])
def test_all_and_department_targets_match(seeded, kw):
    seeded.patch('/api/agent-users/user-a', json={'department': '연구개발팀'})
    pid = policy(seeded, **kw)
    assert check(seeded)['policy_id'] == pid


@pytest.mark.parametrize('kw', [
    {'user_ids': ['user-b']},
    {'user_ids': [], 'departments': ['구매팀']},
    {'agent_ids': ['cursor']},
    {'server_ids': ['other-pg']},
])
def test_policy_for_other_targets_is_ignored(seeded, kw):
    seeded.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'})
    seeded.post('/api/agent-users', json={'id': 'user-b', 'name': 'b', 'department': '구매팀'})
    seeded.post('/api/servers', json={'id': 'other-pg', 'name': 'o', 'database': 'otherdb'})
    policy(seeded, **kw)
    assert check(seeded)['reason'] == 'TABLE_NOT_ALLOWED'


def test_inactive_policy_is_ignored(seeded):
    policy(seeded, is_active=False)
    assert check(seeded)['decision'] == 'DENY'


@pytest.mark.parametrize('path,reason', [
    ('/api/agent-users/user-a', 'USER_INACTIVE'),
    ('/api/agents/claude_code', 'AGENT_INACTIVE'),
    ('/api/servers/biz-pg', 'SERVER_INACTIVE'),
])
def test_inactive_entities_deny_even_with_allow(seeded, path, reason):
    policy(seeded)
    seeded.patch(path, json={'is_active': False})
    result = check(seeded)
    assert result['decision'] == 'DENY' and result['reason'] == reason


@pytest.mark.parametrize('override,reason', [
    ({'user_id': 'ghost'}, 'UNKNOWN_USER'),
    ({'agent_id': 'ghost'}, 'UNKNOWN_AGENT'),
    ({'database': 'unknown_db'}, 'UNKNOWN_SERVER'),
    ({'server_id': 'nope'}, 'UNKNOWN_SERVER'),
])
def test_unknown_entities_deny(seeded, override, reason):
    policy(seeded)
    assert check(seeded, **override)['reason'] == reason


def test_agent_not_assigned_to_user_denies(seeded):
    seeded.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'})
    policy(seeded, all_agents=True, agent_ids=[])
    result = check(seeded, agent_id='cursor')
    assert result['decision'] == 'DENY' and result['reason'] == 'AGENT_NOT_ASSIGNED'


def test_table_level_priority_example(seeded):
    # P1: 전체 READ_ONLY (100), P2: tasks READ_WRITE (10)
    policy(seeded, all_tables=True, priority=100)
    policy(seeded, permission_level='READ_WRITE', all_tables=False, table_names=['public.tasks'], priority=10)
    update = {'action': 'update', 'tables': [{'table': 'public.tasks', 'kind': 'update'}]}
    assert check(seeded, **update)['decision'] == 'ALLOW'
    denied = check(seeded, action='update', tables=[{'table': 'public.expenses', 'kind': 'update'}])
    assert denied['reason'] == 'INSUFFICIENT_PERMISSION' and denied['table'] == 'public.expenses'
    assert denied['required_level'] == 'READ_WRITE' and denied['granted_level'] == 'READ_ONLY'


def test_table_not_listed_and_schema_scope(seeded):
    policy(seeded, all_tables=False, table_names=['public.tasks'])
    result = check(seeded, tables=[{'table': 'public.customers', 'kind': 'read'}])
    assert result['reason'] == 'TABLE_NOT_ALLOWED'
    policy(seeded, permission_level='READ_ONLY', all_schemas=False, schema_names=['sales'], all_tables=True)
    result = check(seeded, tables=[{'table': 'public.customers', 'kind': 'read'}])
    assert result['reason'] == 'TABLE_NOT_ALLOWED'  # 스키마 범위 밖


def test_join_with_one_no_access_table_is_denied_with_that_table(seeded):
    policy(seeded, all_tables=True)
    policy(seeded, permission_level='NO_ACCESS', all_tables=False, table_names=['public.expenses'], priority=5)
    sql = 'SELECT * FROM projects p JOIN expenses x USING (project_id)'
    result = sql_check(seeded, sql)
    assert result['reason'] == 'TABLE_NO_ACCESS' and result['table'] == 'public.expenses'


def test_table_less_read_uses_policy_as_a_whole(seeded):
    policy(seeded, all_tables=False, table_names=['public.tasks'], permission_level='READ_ONLY')
    result = check(seeded, action='read', tables=[])
    assert result['decision'] == 'ALLOW' and result['route'] == 'ro'
    policy(seeded, permission_level='NO_ACCESS', priority=1)  # 전체 범위 NO_ACCESS가 결정
    assert check(seeded, action='read', tables=[])['reason'] == 'TABLE_NO_ACCESS'


def test_table_less_read_without_policy_is_no_matching_policy(seeded):
    assert check(seeded, action='search', tables=[])['reason'] == 'NO_MATCHING_POLICY'


def test_route_is_rw_only_when_a_table_is_written(seeded):
    policy(seeded, permission_level='READ_WRITE')
    assert check(seeded, action='read')['route'] == 'ro'
    assert sql_check(seeded, 'UPDATE customers SET a = 1')['route'] == 'rw'


def test_sql_field_overrides_action_and_tables(seeded):
    policy(seeded, all_tables=True)  # READ_ONLY
    result = check(seeded, action='identity', tables=[], sql="UPDATE tasks SET status = '완료' WHERE task_id = 1")
    assert result['decision'] == 'DENY' and result['reason'] == 'INSUFFICIENT_PERMISSION'
    assert result['action'] == 'update' and result['table'] == 'public.tasks'


@pytest.mark.parametrize('sql,reason', [
    ('GRANT SELECT ON tasks TO x', 'ACTION_NOT_ALLOWED'),
    ('COPY tasks TO STDOUT', 'ACTION_NOT_ALLOWED'),
    ('SET search_path = evil', 'ACTION_NOT_ALLOWED'),
    ('SELEC * FORM x', 'SQL_UNPARSABLE'),
    ('TRUNCATE tasks', 'DDL_DISABLED'),
    ('SELECT * FROM "Employees"', 'TABLE_NAME_UNSUPPORTED'),
])
def test_blocked_kinds_have_reasons(seeded, sql, reason):
    policy(seeded, permission_level='ADMIN', all_tables=True)
    result = sql_check(seeded, sql)
    assert result['decision'] == 'DENY' and result['reason'] == reason and result['message']


def test_ddl_needs_admin_when_enabled(seeded, monkeypatch):
    monkeypatch.setattr(policy_engine, 'get_settings', lambda: type('S', (), {'policy_allow_ddl': True})())
    policy(seeded, permission_level='READ_WRITE', all_tables=True)
    result = sql_check(seeded, 'TRUNCATE tasks')
    assert result['reason'] == 'INSUFFICIENT_PERMISSION' and result['required_level'] == 'ADMIN'


def test_message_is_korean_and_names_the_policy(seeded):
    policy(seeded, name='연구개발팀 조회', all_tables=True)
    result = sql_check(seeded, 'UPDATE tasks SET status = 1')
    assert '연구개발팀 조회' in result['message'] and 'public.tasks' in result['message']


def test_unknown_request_fields_are_ignored_but_required_ones_validated(seeded):
    policy(seeded)
    assert check(seeded, future_field=1)['decision'] == 'ALLOW'
    assert seeded.post('/api/policy/check', json={'user_id': 'user-a'}).status_code == 422


def test_policy_change_applies_to_the_next_request(seeded):
    pid = policy(seeded)
    assert check(seeded)['decision'] == 'ALLOW'
    seeded.patch(f'/api/policies/{pid}', json={'permission_level': 'NO_ACCESS'})
    assert check(seeded)['reason'] == 'TABLE_NO_ACCESS'
