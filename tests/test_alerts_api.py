"""알림 API (docs/ANOMALY_DETECTION.md 7절). 입력 검증은 DB 없이, 동작은 실제 PostgreSQL로 확인한다."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.database import get_db
from app.db.models import AnomalyAlert
from app.detector.runner import run_cycle
from app.main import app
from tests.factory import CFG, add_alert, add_logs, at, finished_window


@pytest.fixture
def mock_client():
    db = MagicMock()
    db.get.return_value = None
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as http:
        yield http
    app.dependency_overrides.clear()


@pytest.mark.parametrize('query', [
    'status=acknowledged', 'rule_id=REPEATED_DENIAL', 'limit=0', 'limit=201', 'offset=-1',
    'user_id=bad%20id', 'agent_id=' + 'x' * 129,
])
def test_list_rejects_bad_query(mock_client, query):
    response = mock_client.get('/api/v1/alerts?' + query)
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'validation_error'


@pytest.mark.parametrize('body', [{}, {'status': 'acknowledged'}, {'status': 'normal', 'note': 'x'}])
def test_review_rejects_bad_body(mock_client, body):
    assert mock_client.patch(f'/api/v1/alerts/{uuid4()}', json=body).status_code == 422


def test_unknown_alert(mock_client):
    assert mock_client.get(f'/api/v1/alerts/{uuid4()}').json()['error']['code'] == 'not_found'
    assert mock_client.patch(f'/api/v1/alerts/{uuid4()}', json={'status': 'normal'}).status_code == 404
    assert mock_client.get('/api/v1/alerts/not-a-uuid').status_code == 422


def test_no_create_or_delete(mock_client):
    assert mock_client.post('/api/v1/alerts', json={}).status_code == 405
    assert mock_client.delete(f'/api/v1/alerts/{uuid4()}').status_code == 405


# ── 실제 PostgreSQL ──────────────────────────────────────

def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


@pytest.mark.integration
def test_list_filters_and_paging(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    add_alert(conn, at(0, 10, 0))
    add_alert(conn, at(0, 10, 20), rule_id='FAILURE_SPIKE', status='suspicious')  # 합치기 전 알림도 보인다
    add_alert(conn, at(0, 3, 0), rule_id='UNUSUAL_HOUR', minutes=60)
    add_alert(conn, at(0, 10, 10), user='u2', status='normal')

    body = client.get('/api/v1/alerts').json()
    assert body['meta'] == {'total': 4, 'limit': 50, 'offset': 0}
    starts = [parse(a['window_start']) for a in body['data']]
    assert starts == [at(0, 10, 20), at(0, 10, 10), at(0, 10, 0), at(0, 3, 0)]  # 최신 구간부터

    def ids(query):
        return [(a['rule_id'], a['user_id']) for a in client.get('/api/v1/alerts?' + query).json()['data']]

    assert ids('status=open') == [('BEHAVIOR_ANOMALY', 'u1'), ('UNUSUAL_HOUR', 'u1')]
    assert ids('rule_id=FAILURE_SPIKE') == [('FAILURE_SPIKE', 'u1')]
    assert ids('user_id=u2') == [('BEHAVIOR_ANOMALY', 'u2')]
    assert ids('agent_id=a1&status=normal') == [('BEHAVIOR_ANOMALY', 'u2')]
    page = client.get('/api/v1/alerts?limit=2&offset=1').json()
    assert page['meta'] == {'total': 4, 'limit': 2, 'offset': 1}
    assert [parse(a['window_start']) for a in page['data']] == starts[1:3]


@pytest.mark.integration
def test_detail_events_are_allowed_calls_in_window(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    start = finished_window(conn)
    calls = add_logs(conn, start, 3, status='failure')
    calls += add_logs(conn, start + timedelta(minutes=1), 2, status='failure', error_code='MCP_RESPONSE_TIMEOUT')
    calls += add_logs(conn, start + timedelta(minutes=2), 1)
    add_logs(conn, start + timedelta(minutes=3), 4, status='denied')
    add_logs(conn, start + timedelta(minutes=10), 1)  # 다음 구간
    run_cycle(conn, CFG)  # 평소 기록 없음: 호출 6건 ≥ 고정 기준 6건

    [alert] = client.get('/api/v1/alerts').json()['data']
    detail = client.get('/api/v1/alerts/' + alert['alert_id']).json()['data']
    assert (detail['rule_id'], detail['baseline']['type']) == ('BEHAVIOR_ANOMALY', 'fixed')
    assert [parse(e['timestamp']) for e in detail['events']] == calls  # 차단 4건, 다음 구간 1건 제외
    assert len(detail['events']) == detail['event_count'] == 6
    assert set(detail['events'][0]) == {'log_id', 'timestamp', 'session_id', 'sequence_no', 'tool_name',
                                        'status', 'error_code', 'duration_ms'}


@pytest.mark.integration
def test_detail_events_of_old_failure_alert(postgres_client):
    """합치기 전의 실패 급증 알림은 예전처럼 센 실패만 근거로 보여 준다."""
    client, session = postgres_client
    conn = session.connection()
    failures = add_logs(conn, at(0, 11, 0), 3, status='failure')
    add_logs(conn, at(0, 11, 1), 2, status='failure', error_code='MCP_RESPONSE_TIMEOUT')
    add_logs(conn, at(0, 11, 2), 1)
    alert_id = add_alert(conn, at(0, 11, 0), rule_id='FAILURE_SPIKE')
    detail = client.get(f'/api/v1/alerts/{alert_id}').json()['data']
    assert [parse(e['timestamp']) for e in detail['events']] == failures  # 타임아웃·성공 제외
    assert {e['error_code'] for e in detail['events']} == {'TOOL_EXECUTION_FAILED'}


@pytest.mark.integration
def test_detail_event_limit(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    start = finished_window(conn)
    add_logs(conn, start, 120, step=timedelta(seconds=4))
    run_cycle(conn, CFG)
    [alert] = client.get('/api/v1/alerts').json()['data']
    detail = client.get('/api/v1/alerts/' + alert['alert_id']).json()['data']
    assert detail['event_count'] == 120
    times = [parse(e['timestamp']) for e in detail['events']]
    assert len(times) == 100 and times == sorted(times) and times[0] == start


@pytest.mark.integration
def test_review(postgres_client):
    client, session = postgres_client
    alert_id = str(add_alert(session.connection(), at(0, 10, 0)))
    url = '/api/v1/alerts/' + alert_id

    normal = client.patch(url, json={'status': 'normal'}).json()['data']
    assert normal['status'] == 'normal' and normal['reviewed_at'] is not None
    again = client.patch(url, json={'status': 'normal'}).json()['data']
    assert again['reviewed_at'] == normal['reviewed_at']  # 같은 상태면 바꾸지 않는다
    assert client.patch(url, json={'status': 'suspicious'}).json()['data']['status'] == 'suspicious'
    reopened = client.patch(url, json={'status': 'open'}).json()['data']
    assert (reopened['status'], reopened['reviewed_at']) == ('open', None)
    row = session.scalar(select(AnomalyAlert).where(AnomalyAlert.alert_id == UUID(alert_id)))
    assert (row.status, row.reviewed_at) == ('open', None)
    assert client.get(url).json()['data']['status'] == 'open'
