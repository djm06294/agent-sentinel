"""로그 목록 API (docs/API_SPEC.md). 입력 검증은 DB 없이, 동작은 실제 PostgreSQL로 확인한다."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.db.database import get_db
from app.main import app
from tests.factory import READ, add_logs, at


@pytest.fixture
def mock_client():
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as http:
        yield http
    app.dependency_overrides.clear()


@pytest.mark.parametrize('query', [
    'status=blocked', 'limit=0', 'limit=201', 'offset=-1', 'user_id=bad%20id', 'agent_id=' + 'x' * 129,
    'session_id=', 'tool_name=-x', 'from=2026-12-01T00:00:00', 'to=yesterday',
])
def test_list_rejects_bad_query(mock_client, query):
    response = mock_client.get('/api/v1/logs?' + query)
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'validation_error'


# ── 실제 PostgreSQL ──────────────────────────────────────

def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


@pytest.mark.integration
def test_list_filters_and_paging(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    add_logs(conn, at(0, 9), 2, step=timedelta(minutes=1), **READ)
    add_logs(conn, at(0, 10), status='failure')
    add_logs(conn, at(0, 11), user='u2', agent='a2', status='denied', tool='search_objects')

    body = client.get('/api/v1/logs').json()
    assert body['meta'] == {'total': 4, 'limit': 50, 'offset': 0}
    times = [parse(log['timestamp']) for log in body['data']]
    assert times == [at(0, 11), at(0, 10), at(0, 9, 1), at(0, 9)]  # 최신부터
    first = body['data'][-1]
    assert first['metadata']['tables'] == ['orders'] and first['metadata']['result_count'] == 10
    assert first['log_id'] and first['received_at']

    def statuses(query):
        return [log['status'] for log in client.get('/api/v1/logs?' + query).json()['data']]

    assert statuses('status=failure') == ['failure']
    assert statuses('user_id=u2') == ['denied']
    assert statuses('agent_id=a1&status=success') == ['success', 'success']
    assert statuses('tool_name=search_objects') == ['denied']
    assert statuses('session_id=test-session') == ['denied', 'failure', 'success', 'success']
    assert statuses('session_id=other') == []

    # from 이상, to 미만. 시간대가 있는 ISO 8601만 받는다
    window = {'from': at(0, 9, 1).isoformat(), 'to': at(0, 11).isoformat()}
    ranged = client.get('/api/v1/logs', params=window).json()
    assert [parse(log['timestamp']) for log in ranged['data']] == [at(0, 10), at(0, 9, 1)]
    assert ranged['meta']['total'] == 2

    page = client.get('/api/v1/logs?limit=2&offset=1').json()
    assert page['meta'] == {'total': 4, 'limit': 2, 'offset': 1}
    assert [parse(log['timestamp']) for log in page['data']] == [at(0, 10), at(0, 9, 1)]
