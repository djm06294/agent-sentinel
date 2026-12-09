"""첫 화면 로그인: 관리자 아이디·비밀번호, 사용자 자가 등록·로그인, 승인 전 차단."""
import bcrypt
import pytest

from admin_api.config import get_settings

PASSWORD = 'correct horse'


@pytest.fixture
def console_login(monkeypatch):
    """관리자 로그인 설정을 켠다 (기본은 로컬 개발 모드라 꺼져 있다)."""
    settings = get_settings()
    monkeypatch.setattr(settings, 'console_user', 'admin')
    monkeypatch.setattr(settings, 'console_password_hash',
                        type(settings.console_password_hash)(bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode()))
    return settings


def test_admin_dev_mode_without_login_settings(client):
    r = client.get('/api/admin/session')
    assert r.status_code == 200 and r.json() == {'user': 'local', 'dev': True}
    assert r.headers['X-Admin-User'] == 'local'


def test_admin_login_sets_cookie_checked_by_session(client, console_login):
    assert client.get('/api/admin/session').status_code == 401
    assert client.post('/api/admin/login', json={'username': 'admin', 'password': 'nope'}).json()['error']['code'] == \
        'invalid_credentials'
    assert client.post('/api/admin/login', json={'username': 'other', 'password': PASSWORD}).status_code == 401
    r = client.post('/api/admin/login', json={'username': 'admin', 'password': PASSWORD})
    assert r.status_code == 200 and 'httponly' in r.headers['set-cookie'].lower()
    r = client.get('/api/admin/session')
    assert r.status_code == 200 and r.headers['X-Admin-User'] == 'admin'
    # 사용자 쿠키나 위조한 값으로는 관리자가 될 수 없다
    client.cookies.set('sentinel_admin', client.cookies.get('sentinel_admin')[:-2] + 'xx')
    assert client.get('/api/admin/session').status_code == 401
    assert client.post('/api/admin/logout').status_code == 204


@pytest.fixture
def agents(client):
    client.post('/api/agents', json={'id': 'claude_code', 'name': 'Claude Code'})
    client.post('/api/agents', json={'id': 'cursor', 'name': 'Cursor'})
    client.patch('/api/agents/cursor', json={'is_active': False})
    return client


REG = {'id': 'kim', 'name': '김주영', 'department': '품질관리팀', 'agent_ids': ['claude_code']}


def test_self_register_is_pending_and_logged_in(agents):
    c = agents
    assert [a['id'] for a in c.get('/api/self/agents').json()] == ['claude_code']  # 비활성 에이전트는 빠진다
    assert c.post('/api/self/register', json={**REG, 'agent_ids': []}).status_code == 422
    assert c.post('/api/self/register', json={**REG, 'agent_ids': ['cursor']}).status_code == 422
    assert c.post('/api/self/register', json={**REG, 'department': '보안팀'}).status_code == 422
    # 승인 여부를 스스로 정할 수 없다
    assert c.post('/api/self/register', json={**REG, 'is_approved': True}).status_code == 422

    r = c.post('/api/self/register', json=REG)
    assert r.status_code == 201
    me = r.json()
    assert me['is_approved'] is False and me['has_policy'] is False and me['token']['status'] == 'none'
    assert me['agents'] == [{'id': 'claude_code', 'name': 'Claude Code'}]
    assert c.get('/api/self/me').json()['id'] == 'kim'
    # 같은 ID로는 덮어쓸 수 없다
    assert c.post('/api/self/register', json={**REG, 'name': '다른사람'}).status_code == 409
    assert c.get('/api/agent-users/kim').json()['name'] == '김주영'


def test_self_login_needs_all_three_values(agents):
    c = agents
    c.post('/api/self/register', json=REG)
    c.post('/api/self/logout')
    c.cookies.clear()
    assert c.get('/api/self/me').status_code == 401
    login = {k: REG[k] for k in ('id', 'name', 'department')}
    for wrong in ({'name': '김영희'}, {'department': '구매팀'}, {'id': 'nobody'}):
        r = c.post('/api/self/login', json={**login, **wrong})
        assert r.status_code == 401 and r.json()['error']['code'] == 'login_failed'
    r = c.post('/api/self/login', json={**login, 'name': ' 김주영 '})
    assert r.status_code == 200 and r.json()['id'] == 'kim'
    assert c.get('/api/self/me').json()['id'] == 'kim'
    # 사용자 쿠키는 관리자 세션이 아니다
    assert c.cookies.get('sentinel_admin') is None


def test_unapproved_user_is_denied_and_cannot_get_token(agents):
    c = agents
    c.post('/api/self/register', json=REG)
    c.post('/api/servers', json={'id': 'biz-pg', 'name': '업무 DB', 'database': 'mydb'})
    c.post('/api/policies', json={'name': 'p', 'user_ids': ['kim'], 'agent_ids': ['claude_code'],
                                  'server_ids': ['biz-pg'], 'permission_level': 'READ_ONLY'})
    req = {'user_id': 'kim', 'agent_id': 'claude_code', 'database': 'mydb', 'sql': 'SELECT 1'}
    assert c.post('/api/policy/check', json=req).json()['reason'] == 'USER_NOT_APPROVED'
    assert c.post('/api/agent-users/kim/token').json()['error']['code'] == 'unapproved_user'
    assert c.get('/api/self/me').json()['has_policy'] is True

    assert c.patch('/api/agent-users/kim', json={'is_approved': True}).json()['is_approved'] is True
    assert c.post('/api/policy/check', json=req).json()['decision'] == 'ALLOW'
    assert c.post('/api/agent-users/kim/token').status_code == 201
    me = c.get('/api/self/me').json()
    assert me['is_approved'] is True and me['token']['status'] == 'active' and 'token_hash' not in me


def test_admin_created_user_is_approved(client):
    assert client.post('/api/agent-users', json={'id': 'u1', 'name': 'a'}).json()['is_approved'] is True
