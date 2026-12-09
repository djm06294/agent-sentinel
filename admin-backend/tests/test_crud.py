def test_user_create_get_update_list(client):
    r = client.post('/api/agent-users', json={'id': 'user-a', 'name': ' 김주영 ', 'department': '연구개발팀'})
    assert r.status_code == 201
    assert r.json()['name'] == '김주영'
    assert r.json()['is_active'] is True

    assert client.post('/api/agent-users', json={'id': 'user-a', 'name': 'x'}).json()['error']['code'] == \
        'already_exists'

    r = client.patch('/api/agent-users/user-a', json={'is_active': False})
    assert r.status_code == 200 and r.json()['is_active'] is False and r.json()['department'] == '연구개발팀'

    assert [u['id'] for u in client.get('/api/agent-users').json()] == ['user-a']
    assert client.get('/api/agent-users/nobody').status_code == 404


def test_validation_errors_report_fields_without_echoing_input(client):
    r = client.post('/api/agent-users', json={'id': 'bad id!', 'name': 'secret-value', 'extra': 1})
    assert r.status_code == 422
    body = r.json()['error']
    assert body['code'] == 'validation_error'
    assert {tuple(f['loc']) for f in body['fields']} == {('id',), ('extra',)}
    assert 'secret-value' not in r.text


def test_patch_rejects_null_for_required_field(client):
    client.post('/api/agent-users', json={'id': 'user-a', 'name': 'a'})
    assert client.patch('/api/agent-users/user-a', json={'name': None}).status_code == 422
    # 선택 필드는 null로 비울 수 있다
    client.patch('/api/agent-users/user-a', json={'department': '구매팀'})
    assert client.patch('/api/agent-users/user-a', json={'department': None}).json()['department'] is None


def test_user_has_no_email_and_department_is_fixed_list(client):
    # 이메일은 받지 않는다
    assert client.post('/api/agent-users', json={'id': 'u1', 'name': 'a', 'email': 'a@example.com'}
                       ).status_code == 422
    assert client.post('/api/agent-users', json={'id': 'u1', 'name': 'a', 'department': '보안팀'}
                       ).status_code == 422
    r = client.post('/api/agent-users', json={'id': 'u1', 'name': 'a', 'department': '품질관리팀'})
    assert r.status_code == 201 and 'email' not in r.json() and r.json()['has_token'] is False
    assert client.patch('/api/agent-users/u1', json={'department': '없는팀'}).status_code == 422


def test_delete_user_removes_it_from_policies(seeded):
    c = seeded
    c.post('/api/agent-users', json={'id': 'user-b', 'name': 'b'})
    body = {'name': 'p', 'agent_ids': ['claude_code'], 'server_ids': ['biz-pg'], 'permission_level': 'READ_ONLY'}
    shared = c.post('/api/policies', json={**body, 'user_ids': ['user-a', 'user-b']}).json()
    only_a = c.post('/api/policies', json={**body, 'user_ids': ['user-a']}).json()

    assert c.delete('/api/agent-users/user-a').status_code == 204
    assert c.get('/api/agent-users/user-a').status_code == 404
    assert c.delete('/api/agent-users/user-a').status_code == 404
    assert c.get(f"/api/policies/{shared['id']}").json()['user_ids'] == ['user-b']
    # 대상이 비어도 정책은 남는다 (아무에게도 맞지 않음)
    assert c.get(f"/api/policies/{only_a['id']}").json()['user_ids'] == []
    # 같은 ID로 다시 등록할 수 있다
    assert c.post('/api/agent-users', json={'id': 'user-a', 'name': 'a'}).status_code == 201


def test_agent_kind_is_fixed_list(client):
    assert client.post('/api/agents', json={'id': 'my-agent', 'name': 'x'}).status_code == 422
    r = client.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'})
    assert r.status_code == 201 and r.json() == {**r.json(), 'id': 'cursor', 'is_active': True}
    assert client.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'}).status_code == 409
    assert client.patch('/api/agents/cursor', json={'is_active': False}).json()['is_active'] is False


def test_user_agent_link_requires_existing_agent(client):
    r = client.post('/api/agent-users', json={'id': 'u1', 'name': 'a', 'agent_ids': ['cursor']})
    assert r.status_code == 422 and r.json()['error']['code'] == 'invalid_reference'

    client.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'})
    r = client.post('/api/agent-users', json={'id': 'u1', 'name': 'a', 'agent_ids': ['cursor']})
    assert r.status_code == 201 and r.json()['agent_ids'] == ['cursor']
    assert client.patch('/api/agent-users/u1', json={'agent_ids': ['codex']}).status_code == 422
    assert client.patch('/api/agent-users/u1', json={'agent_ids': None}).status_code == 422
    assert client.patch('/api/agent-users/u1', json={'agent_ids': []}).json()['agent_ids'] == []


def test_server_crud_and_type_validation(client):
    assert client.post('/api/servers', json={'id': 's1', 'name': 'n', 'database': 'd', 'db_type': 'mongo'}
                       ).status_code == 422
    assert client.post('/api/servers', json={'id': 's1', 'name': 'n', 'database': 'd', 'host': 'h'}
                       ).status_code == 422
    r = client.post('/api/servers', json={'id': 's1', 'name': 'n', 'database': 'mydb'})
    assert r.status_code == 201 and r.json()['db_type'] == 'POSTGRESQL' and r.json()['mcp_type'] == 'DBHUB'
    assert client.patch('/api/servers/s1', json={'db_type': 'ORACLE'}).json()['db_type'] == 'ORACLE'


def test_policy_crud(seeded):
    c = seeded
    body = {'name': '주영 업무DB 허용', 'user_ids': ['user-a'], 'agent_ids': ['claude_code'],
            'server_ids': ['biz-pg'], 'permission_level': 'READ_ONLY'}
    r = c.post('/api/policies', json=body)
    assert r.status_code == 201
    policy = r.json()
    assert policy['priority'] == 100 and policy['all_users'] is False and policy['departments'] == []
    assert policy['all_schemas'] is True and policy['all_tables'] is True and policy['table_names'] == []
    assert policy['created_by'] is None

    assert c.post('/api/policies', json={**body, 'user_ids': ['ghost']}).status_code == 422
    assert c.post('/api/policies', json={**body, 'agent_ids': ['cursor']}).status_code == 422  # 등록 안 된 종류
    assert c.post('/api/policies', json={**body, 'server_ids': ['nope']}).status_code == 422
    assert c.post('/api/policies', json={**body, 'departments': ['없는팀']}).status_code == 422
    assert c.post('/api/policies', json={**body, 'permission_level': 'allow'}).status_code == 422
    # 예전 형식(effect)은 더 받지 않는다
    assert c.post('/api/policies', json={**body, 'effect': 'ALLOW'}).status_code == 422
    # "전체"가 아니면 하나 이상 골라야 한다
    assert c.post('/api/policies', json={**body, 'user_ids': []}).status_code == 422
    assert c.post('/api/policies', json={**body, 'server_ids': []}).status_code == 422

    # "전체"를 고르면 목록은 비워서 저장
    r = c.post('/api/policies', json={**body, 'all_agents': True})
    assert r.status_code == 201 and r.json()['agent_ids'] == []
    c.delete(f"/api/policies/{r.json()['id']}")

    r = c.patch(f"/api/policies/{policy['id']}", json={'permission_level': 'NO_ACCESS', 'priority': 10})
    assert r.json()['permission_level'] == 'NO_ACCESS' and r.json()['priority'] == 10
    assert c.patch(f"/api/policies/{policy['id']}", json={'user_ids': []}).status_code == 422
    r = c.patch(f"/api/policies/{policy['id']}", json={'all_users': True})
    assert r.json()['all_users'] is True and r.json()['user_ids'] == []

    assert len(c.get('/api/policies').json()) == 1

    assert c.delete(f"/api/policies/{policy['id']}").status_code == 204
    assert c.get(f"/api/policies/{policy['id']}").status_code == 404
    assert c.get('/api/policies/not-a-uuid').status_code == 422


def test_delete_server_removes_it_from_policies(seeded):
    c = seeded
    assert c.post('/api/servers', json={'id': 'biz-2', 'name': '둘째', 'database': 'mydb'}).status_code == 201
    body = {'name': 'p', 'agent_ids': ['claude_code'], 'user_ids': ['user-a'], 'permission_level': 'READ_ONLY'}
    shared = c.post('/api/policies', json={**body, 'server_ids': ['biz-pg', 'biz-2']}).json()
    only = c.post('/api/policies', json={**body, 'server_ids': ['biz-pg']}).json()

    assert c.delete('/api/servers/biz-pg').status_code == 204
    assert c.get('/api/servers/biz-pg').status_code == 404
    assert c.delete('/api/servers/biz-pg').status_code == 404
    assert c.get(f"/api/policies/{shared['id']}").json()['server_ids'] == ['biz-2']
    # 대상이 비어도 정책은 남는다 (아무 서버에도 맞지 않음)
    assert c.get(f"/api/policies/{only['id']}").json()['server_ids'] == []


def test_policy_scope_rules_and_lowercasing(seeded):
    c = seeded
    body = {'name': '범위', 'user_ids': ['user-a'], 'agent_ids': ['claude_code'], 'server_ids': ['biz-pg'],
            'permission_level': 'READ_WRITE'}
    # 전체 스키마인데 전체 테이블도 아니면 테이블을 골라야 한다
    assert c.post('/api/policies', json={**body, 'all_tables': False}).status_code == 422
    # 스키마를 골랐는데 전체 스키마가 아니면 스키마를 하나 이상 골라야 한다
    assert c.post('/api/policies', json={**body, 'all_schemas': False}).status_code == 422
    # 테이블의 스키마가 고른 스키마 안에 없으면 422
    assert c.post('/api/policies', json={**body, 'all_schemas': False, 'schema_names': ['sales'],
                                         'all_tables': False, 'table_names': ['public.tasks']}).status_code == 422

    r = c.post('/api/policies', json={**body, 'all_tables': False, 'table_names': ['Public.Tasks', 'public.tasks']})
    assert r.status_code == 201
    assert r.json()['table_names'] == ['public.tasks'] and r.json()['all_schemas'] is True
    assert r.json()['schema_names'] == []

    # 따옴표 대문자·형식 위반 이름
    assert c.post('/api/policies', json={**body, 'all_tables': False, 'table_names': ['public.my-table']}
                  ).status_code == 422


def test_policy_records_admin_user_from_header(seeded):
    c = seeded
    body = {'name': '작성자', 'user_ids': ['user-a'], 'agent_ids': ['claude_code'], 'server_ids': ['biz-pg'],
            'permission_level': 'READ_ONLY'}
    r = c.post('/api/policies', json=body, headers={'X-Admin-User': 'admin'})
    assert r.json()['created_by'] == 'admin' and r.json()['updated_by'] == 'admin'
    r = c.patch(f"/api/policies/{r.json()['id']}", json={'priority': 5}, headers={'X-Admin-User': 'boss'})
    assert r.json()['created_by'] == 'admin' and r.json()['updated_by'] == 'boss'


def test_departments_are_fixed_list_plus_legacy_values(client, db_session):
    fixed = ['연구개발팀', '생산관리팀', '품질관리팀', '구매팀', '경영지원팀']
    assert client.get('/api/departments').json() == fixed
    # 고정 목록 전에 입력된 부서 값은 정책에서 계속 고를 수 있다
    from admin_api.models import AgentUser
    db_session.add(AgentUser(id='old', name='o', department='보안팀', agent_ids=[]))
    db_session.commit()
    assert client.get('/api/departments').json() == [*fixed, '보안팀']


def test_health(client):
    assert client.get('/health').json() == {'status': 'ok'}
    assert client.get('/ready').json() == {'status': 'ready'}
