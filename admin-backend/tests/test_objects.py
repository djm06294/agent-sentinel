"""대상 DB 테이블 목록 API (명세 E-1): 설정이 없거나 DB가 다르면 503, 맞으면 목록."""
from admin_api import routes


def _server(client, database='enterprise_db'):
    assert client.post('/api/servers', json={'id': 'biz-pg', 'name': '업무 DB', 'database': database}).status_code == 201


def test_unconfigured_is_503(client, monkeypatch):
    _server(client)
    monkeypatch.setattr(routes, 'get_settings', lambda: type('S', (), {'business_db_url': None})())
    r = client.get('/api/servers/biz-pg/objects')
    assert r.status_code == 503 and r.json()['error']['code'] == 'objects_unavailable'


def test_database_mismatch_is_503(client, monkeypatch):
    _server(client, database='otherdb')
    from pydantic import SecretStr
    from admin_api.config import Settings
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(business_db_url=SecretStr(
        'postgresql+psycopg://ro:x@business-db:5432/enterprise_db')))
    r = client.get('/api/servers/biz-pg/objects')
    assert r.status_code == 503
    assert "'otherdb'" in r.json()['error']['message'] and "'enterprise_db'" in r.json()['error']['message']


def test_lists_tables_when_database_matches(client, monkeypatch):
    _server(client)
    from pydantic import SecretStr
    from admin_api.config import Settings
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(business_db_url=SecretStr(
        'postgresql+psycopg://ro:x@business-db:5432/enterprise_db')))
    monkeypatch.setattr(routes, 'list_tables', lambda url: [{'schema': 'public', 'table': 'employees'}])
    r = client.get('/api/servers/biz-pg/objects')
    assert r.status_code == 200 and r.json() == [{'schema': 'public', 'table': 'employees'}]


def test_business_database_choices_come_from_settings(client, monkeypatch):
    from pydantic import SecretStr
    from admin_api.config import Settings
    monkeypatch.setattr(routes, 'get_settings', lambda: Settings(business_db_url=SecretStr(
        'postgresql+psycopg://ro:x@business-db:5432/enterprise_db')))
    assert client.get('/api/business-databases').json() == ['enterprise_db']
    monkeypatch.setattr(routes, 'get_settings', lambda: type('S', (), {'business_db_url': None})())
    assert client.get('/api/business-databases').json() == []


def test_unknown_server_is_404(client):
    assert client.get('/api/servers/nope/objects').status_code == 404
