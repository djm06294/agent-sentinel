from admin_api import tokens
from admin_api.models import AgentUser


def _user(client, uid='user-a', **extra):
    body = {'id': uid, 'name': '김주영', **extra}
    assert client.post('/api/agent-users', json=body).status_code == 201


def test_issue_returns_token_once_and_stores_only_hash(client, db_session):
    _user(client)
    r = client.post('/api/agent-users/user-a/token')
    assert r.status_code == 201
    token = r.json()['token']
    assert token.startswith('sat_') and len(token) > 40

    stored = db_session.get(AgentUser, 'user-a').token_hash
    assert stored == tokens.hash_token(token)
    assert token not in stored

    user = client.get('/api/agent-users/user-a').json()
    assert user['has_token'] is True
    assert token not in client.get('/api/agent-users').text


def test_reissue_invalidates_previous_token(client, db_session):
    _user(client)
    first = client.post('/api/agent-users/user-a/token').json()['token']
    second = client.post('/api/agent-users/user-a/token').json()['token']
    stored = db_session.get(AgentUser, 'user-a').token_hash
    assert tokens.token_matches(second, stored)
    assert not tokens.token_matches(first, stored)


def test_revoke_clears_token(client, db_session):
    _user(client)
    token = client.post('/api/agent-users/user-a/token').json()['token']
    assert client.delete('/api/agent-users/user-a/token').status_code == 204
    stored = db_session.get(AgentUser, 'user-a').token_hash
    assert stored is None
    assert not tokens.token_matches(token, stored)
    assert client.get('/api/agent-users/user-a').json()['has_token'] is False


def test_issue_for_missing_or_inactive_user(client):
    assert client.post('/api/agent-users/nobody/token').status_code == 404
    _user(client, 'user-c')
    client.patch('/api/agent-users/user-c', json={'is_active': False})
    r = client.post('/api/agent-users/user-c/token')
    assert r.status_code == 409 and r.json()['error']['code'] == 'inactive_user'


def test_token_matches_rejects_bad_input():
    token = tokens.generate_token()
    stored = tokens.hash_token(token)
    assert tokens.token_matches(token, stored)
    assert not tokens.token_matches(token, None)
    assert not tokens.token_matches('wrong', stored)
    assert not tokens.token_matches(token.replace('sat_', 'xyz_'), stored)
