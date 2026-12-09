"""정책 엔진: 정책 없음 / 우선순위 1등이 결정 / 같은 순위는 DENY / 전체·부서 선택 / 비활성·미등록 경계 사례."""
import pytest

REQ = {'user_id': 'user-a', 'agent_id': 'claude_code', 'database': 'mydb',
       'session_id': 's1', 'tool_name': 'execute_sql', 'action': 'SELECT', 'tables': ['customers']}


def policy(c, **kw):
    body = {'name': 'p', 'user_ids': ['user-a'], 'agent_ids': ['claude_code'], 'server_ids': ['biz-pg'],
            'effect': 'ALLOW', **kw}
    r = c.post('/api/policies', json=body)
    assert r.status_code == 201, r.text
    return r.json()['id']


def check(c, **kw):
    r = c.post('/api/policy/check', json={**REQ, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_no_policy_is_default_deny(seeded):
    assert check(seeded) == {'decision': 'DENY', 'policy_id': None, 'reason': 'NO_MATCHING_POLICY'}


def test_allow_only(seeded):
    pid = policy(seeded)
    assert check(seeded) == {'decision': 'ALLOW', 'policy_id': pid, 'reason': None}


def test_lowest_priority_number_decides(seeded):
    allow_id = policy(seeded, priority=1)
    policy(seeded, effect='DENY', priority=9000)
    assert check(seeded) == {'decision': 'ALLOW', 'policy_id': allow_id, 'reason': None}

    deny_id = policy(seeded, effect='DENY', priority=0)
    assert check(seeded) == {'decision': 'DENY', 'policy_id': deny_id, 'reason': 'POLICY_DENY'}


def test_same_priority_deny_wins(seeded):
    policy(seeded, priority=10)
    deny_id = policy(seeded, effect='DENY', priority=10)
    assert check(seeded)['policy_id'] == deny_id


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
    assert check(seeded)['reason'] == 'NO_MATCHING_POLICY'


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
    assert check(seeded) == {'decision': 'DENY', 'policy_id': None, 'reason': reason}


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
    assert check(seeded, agent_id='cursor') == {'decision': 'DENY', 'policy_id': None,
                                                'reason': 'AGENT_NOT_ASSIGNED'}


def test_explicit_server_id(seeded):
    pid = policy(seeded)
    assert check(seeded, server_id='biz-pg')['policy_id'] == pid


def test_unknown_request_fields_are_ignored_but_required_ones_validated(seeded):
    policy(seeded)
    assert check(seeded, future_field=1)['decision'] == 'ALLOW'
    assert seeded.post('/api/policy/check', json={'user_id': 'user-a'}).status_code == 422
