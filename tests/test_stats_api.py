"""대시보드 통계 API (docs/API_SPEC.md). 입력 검증은 DB 없이, 집계는 실제 PostgreSQL로 확인한다."""
from datetime import date, datetime, time, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.database import get_db
from app.main import app
from tests.factory import KST, add_alert, add_logs


@pytest.fixture
def mock_client():
    app.dependency_overrides[get_db] = lambda: MagicMock()
    with TestClient(app, raise_server_exceptions=False) as http:
        yield http
    app.dependency_overrides.clear()


@pytest.mark.parametrize('query', ['days=0', 'days=91', 'days=week'])
def test_rejects_bad_days(mock_client, query):
    response = mock_client.get('/api/v1/stats?' + query)
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'validation_error'


# ── 실제 PostgreSQL ──────────────────────────────────────

@pytest.mark.integration
def test_daily_counts_top_subjects_and_alerts(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    today = conn.scalar(select(func.now())).astimezone(KST).date()

    def day_at(back: int, minute: int = 1) -> datetime:
        # 자정 직후로 두어 테스트를 언제 돌려도 같은 날에 들어간다
        return datetime.combine(today - timedelta(days=back), time(0, minute), tzinfo=KST)

    add_logs(conn, day_at(0), 3)
    add_logs(conn, day_at(0, 5), status='failure')
    add_logs(conn, day_at(0, 6), user='u2', agent='a2', status='denied')
    add_logs(conn, day_at(2), 2, user='u2')
    add_logs(conn, day_at(1) - timedelta(minutes=2))       # 이틀 전 23:59 (한국 시각) → 이틀 전으로 센다
    add_logs(conn, day_at(7), 4)                            # 7일 기간 밖
    add_alert(conn, day_at(0))
    add_alert(conn, day_at(1), status='normal')

    body = client.get('/api/v1/stats?days=7').json()['data']
    assert body['timezone'] == 'Asia/Seoul' and body['days'] == 7

    daily = body['daily']
    assert [date.fromisoformat(d['date']) for d in daily] == [today - timedelta(days=b) for b in range(6, -1, -1)]
    assert daily[-1] == {'date': today.isoformat(), 'success': 3, 'failure': 1, 'denied': 1, 'total': 5}
    assert body['today'] == daily[-1]
    assert daily[-2]['total'] == 0                          # 기록 없는 날도 0으로 남는다
    assert daily[-3] == {'date': (today - timedelta(days=2)).isoformat(),
                         'success': 3, 'failure': 0, 'denied': 0, 'total': 3}
    assert sum(d['total'] for d in daily) == 8

    assert body['top_users'] == [{'id': 'u1', 'total': 5, 'failure': 1, 'denied': 0},
                                 {'id': 'u2', 'total': 3, 'failure': 0, 'denied': 1}]
    assert [a['id'] for a in body['top_agents']] == ['a1', 'a2']

    # 알림 두 건 모두 방금 만들어 오늘 생긴 것이고, 미판정은 하나
    assert body['open_alerts'] == 1 and body['alerts_today'] == 2

    assert client.get('/api/v1/stats').json()['data']['days'] == 14
