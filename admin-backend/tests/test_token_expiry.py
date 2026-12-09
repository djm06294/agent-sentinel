import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from admin_api import routes, tokens
from admin_api.config import Settings
from admin_api.models import AgentUser, EnrollmentCode

GATE_URL = 'https://52-78-23-66.sslip.io/gate'


@pytest.fixture
def gate_url(monkeypatch):
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(gate_public_url=GATE_URL))


def _user(client, uid='user-a'):
    assert client.post('/api/agent-users', json={'id': uid, 'name': '김주영'}).status_code == 201


def _days_from_now(iso_text: str) -> float:
    expires = datetime.fromisoformat(iso_text.replace('Z', '+00:00'))
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return (expires - tokens.utc_now()).total_seconds() / 86400


def test_issue_defaults_to_90_days_and_accepts_custom_period(client, db_session):
    _user(client)
    default = client.post('/api/agent-users/user-a/token').json()
    assert 89 < _days_from_now(default['expires_at']) <= 90
    custom = client.post('/api/agent-users/user-a/token', json={'expires_in_days': 7}).json()
    assert 6 < _days_from_now(custom['expires_at']) <= 7
    assert db_session.get(AgentUser, 'user-a').token_expires_at is not None


@pytest.mark.parametrize('days', [0, 366])
def test_issue_rejects_period_out_of_range(client, days):
    _user(client)
    assert client.post('/api/agent-users/user-a/token', json={'expires_in_days': days}).status_code == 422


def test_status_reports_active_then_expired(client, db_session):
    _user(client)
    assert client.get('/api/agent-users/user-a/token').json()['status'] == 'none'
    client.post('/api/agent-users/user-a/token', json={'expires_in_days': 3})
    status = client.get('/api/agent-users/user-a/token').json()
    assert status['has_token'] is True and status['status'] == 'active' and status['expires_at']

    db_session.get(AgentUser, 'user-a').token_expires_at = tokens.utc_now() - timedelta(minutes=1)
    db_session.commit()
    assert client.get('/api/agent-users/user-a/token').json()['status'] == 'expired'


def test_patch_changes_expiry_without_reissuing(client, db_session):
    _user(client)
    token = client.post('/api/agent-users/user-a/token', json={'expires_in_days': 3}).json()['token']
    stored_before = db_session.get(AgentUser, 'user-a').token_hash

    r = client.patch('/api/agent-users/user-a/token', json={
        'expires_at': (tokens.utc_now() + timedelta(days=30)).isoformat()})
    assert r.status_code == 200
    assert 29 < _days_from_now(r.json()['expires_at']) <= 30
    # 토큰 값은 그대로다
    assert db_session.get(AgentUser, 'user-a').token_hash == stored_before
    assert tokens.token_matches(token, stored_before)


def test_patch_rejects_past_too_far_and_missing_token(client):
    _user(client)
    past = (tokens.utc_now() - timedelta(days=1)).isoformat()
    far = (tokens.utc_now() + timedelta(days=400)).isoformat()
    assert client.patch('/api/agent-users/user-a/token', json={'expires_at': past}).status_code == 409
    client.post('/api/agent-users/user-a/token')
    assert client.patch('/api/agent-users/user-a/token', json={'expires_at': past}).status_code == 422
    assert client.patch('/api/agent-users/user-a/token', json={'expires_at': far}).status_code == 422


def test_revoke_clears_token_and_expiry(client, db_session):
    _user(client)
    client.post('/api/agent-users/user-a/token')
    assert client.delete('/api/agent-users/user-a/token').status_code == 204
    user = db_session.get(AgentUser, 'user-a')
    assert user.token_hash is None and user.token_expires_at is None
    assert client.get('/api/agent-users/user-a/token').json()['status'] == 'none'


def test_enrollment_string_carries_gate_and_one_time_code(client, db_session, gate_url):
    _user(client)
    r = client.post('/api/agent-users/user-a/enrollment', json={'expires_in_days': 30})
    assert r.status_code == 201
    body = r.json()
    assert body['enrollment'].startswith('ENR-') and body['token_expires_in_days'] == 30
    minutes_left = (_days_from_now(body['code_expires_at']) * 24 * 60)
    assert 9 < minutes_left <= 10

    raw = body['enrollment'][4:]
    payload = json.loads(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))
    assert payload['g'] == GATE_URL and payload['c'].startswith('enr_')

    # DB에는 코드의 해시와 기간만 있다. 등록 문자열 원문은 없다.
    row = db_session.query(EnrollmentCode).one()
    assert row.code_hash == tokens.hash_token(payload['c'])
    assert row.token_days == 30 and row.used_at is None
    assert payload['c'] not in str(row.__dict__)


def test_new_enrollment_invalidates_previous_unused_code(client, db_session, gate_url):
    _user(client)
    client.post('/api/agent-users/user-a/enrollment')
    client.post('/api/agent-users/user-a/enrollment')
    rows = db_session.query(EnrollmentCode).order_by(EnrollmentCode.id).all()
    assert len(rows) == 2
    assert rows[0].used_at is not None and rows[1].used_at is None


def test_enrollment_needs_gate_url_and_active_user(client, gate_url, monkeypatch):
    _user(client)
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(gate_public_url=''))
    assert client.post('/api/agent-users/user-a/enrollment').status_code == 503
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(gate_public_url=GATE_URL))
    client.patch('/api/agent-users/user-a', json={'is_active': False})
    r = client.post('/api/agent-users/user-a/enrollment')
    assert r.status_code == 409 and r.json()['error']['code'] == 'inactive_user'


def test_user_read_shows_token_expiry(client):
    _user(client)
    client.post('/api/agent-users/user-a/token', json={'expires_in_days': 5})
    user = client.get('/api/agent-users/user-a').json()
    assert user['has_token'] is True and user['token_expires_at']
