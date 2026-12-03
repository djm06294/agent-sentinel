"""학습 모델 탐지 주기 (docs/ANOMALY_DETECTION.md 12절). 실제 PostgreSQL에서 돈다."""
from datetime import datetime, time, timedelta, timezone

import pytest
from sqlalchemy import func, select, text

from app.db.models import AnomalyAlert, WindowScore
from app.detector.model_cycle import MODEL_LOCK_KEY, load_history, run_model_cycle
from tests.factory import CFG, KST, add_alert, add_logs

pytestmark = pytest.mark.integration


@pytest.fixture
def window(connection):
    """이미 끝난 10분 구간의 시작 (한국 시각)."""
    now = connection.scalar(select(func.now())).astimezone(timezone.utc)
    start = now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0) - timedelta(minutes=40)
    return start.astimezone(KST)


def sql(kind, nbytes, tables=(), *, returned=None, changed=None):
    """Gateway가 SQL을 분석해 남기는 action과 metadata (docs/GATEWAY_LOG_SPEC.md 2절)."""
    meta = {'transport': 'stdio', 'resource_type': 'table', 'request_bytes': nbytes}
    if tables:
        meta.update(tables=list(tables), table_count=len(tables))
    if returned is not None:
        meta['result_count'] = returned
    if changed is not None:
        meta['rows_affected'] = changed
    return {'action': kind, 'metadata': meta}


READ = sql('read', 100, ['orders'], returned=10)


def usual_history(conn, window, agent='a1', **log):
    """3–5일 전 같은 시각의 두 구간에 5건씩: 평소 구간 6개, 3일. 학습 모델이 재는 48시간보다 앞이다."""
    for back in (3, 4, 5):
        for minutes in (0, 10):
            add_logs(conn, window - timedelta(days=back) + timedelta(minutes=minutes), 5, agent=agent, **log)


def alerts(conn):
    return conn.execute(select(AnomalyAlert).where(AnomalyAlert.rule_id == 'BEHAVIOR_ANOMALY')).all()


def scores(conn):
    return conn.execute(select(WindowScore).order_by(WindowScore.window_start)).all()


def test_first_delete_makes_alert_once(connection, window):
    usual_history(connection, window, **READ)
    times = add_logs(connection, window, 4, **READ)
    times += add_logs(connection, window + timedelta(minutes=1), 1, **sql('delete', 80, ['orders'], changed=500))

    result = run_model_cycle(connection, CFG)
    assert (result.scored, result.created) == ({'anomalous': 1}, 1)
    [alert] = alerts(connection)
    assert (alert.window_start, alert.window_end) == (window, window + timedelta(minutes=10))
    assert (alert.event_count, alert.threshold, alert.status) == (5, 1, 'open')
    assert (alert.first_event_at, alert.last_event_at) == (times[0], times[-1])
    base = alert.baseline
    assert (base['type'], base['model'], base['features']) == ('model', 'knn-v1', 'sql')
    assert (base['active_windows'], base['active_days']) == (6, 3)
    assert base['score'] > base['threshold'] == 3.0
    assert {'aspect': '삭제(DELETE)', 'usual': '0건', 'current': '1건'} in base['differences']
    assert {d['aspect'] for d in base['differences']} >= {'바뀐 행(합계)', '바뀐 행(한 번 최대)'}
    assert base['title'].endswith('평소와 다름') and '학습한 모델' in base['reason']
    assert 'orders' not in str(base)  # 테이블 이름은 알림에 남기지 않는다

    [score] = scores(connection)
    assert (score.result, score.call_count, round(score.score, 2)) == ('anomalous', 5, base['score'])
    assert run_model_cycle(connection, CFG).scored == {}  # 같은 구간은 다시 재지 않는다
    assert len(alerts(connection)) == 1


def test_usual_window_is_recorded_as_normal(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    assert run_model_cycle(connection, CFG).scored == {'normal': 1}
    [score] = scores(connection)
    assert score.result == 'normal' and score.score < score.threshold == 3.0
    assert alerts(connection) == []


def test_without_history_there_is_no_model(connection, window):
    add_logs(connection, window, 50, **sql('delete', 80, ['orders'], changed=500))
    assert run_model_cycle(connection, CFG).scored == {'no_model': 1}
    [score] = scores(connection)
    assert (score.result, score.score, score.threshold) == ('no_model', None, None)
    assert alerts(connection) == []


def test_late_logs_are_scored_again(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    assert run_model_cycle(connection, CFG).scored == {'normal': 1}

    add_logs(connection, window + timedelta(minutes=5), 1, **sql('delete', 80, ['orders'], changed=500))
    result = run_model_cycle(connection, CFG)
    assert (result.scored, result.created) == ({'anomalous': 1}, 1)
    [score] = scores(connection)
    assert (score.result, score.call_count) == ('anomalous', 6)

    add_logs(connection, window + timedelta(minutes=6), 2, **READ)
    result = run_model_cycle(connection, CFG)
    assert (result.created, result.updated) == (0, 1)  # 알림은 그대로 두고 건수만 고친다
    [alert] = alerts(connection)
    assert alert.event_count == 8


def test_unfinished_and_old_windows_are_not_scored(connection, window):
    usual_history(connection, window, **READ)
    now = connection.scalar(select(func.now())).astimezone(KST)
    add_logs(connection, now - timedelta(seconds=30), 1, **READ)          # 아직 끝나지 않은 구간
    add_logs(connection, window - timedelta(hours=49), 5, **READ)        # 48시간보다 오래된 구간
    assert run_model_cycle(connection, CFG).scored == {}


def test_open_alert_windows_are_not_learned(connection, window):
    """열려 있거나 의심으로 판정된 구간은 평소 행동으로 배우지 않는다. 정상으로 판정된 구간은 배운다."""
    usual_history(connection, window, **READ)
    for back in (3, 4):
        add_alert(connection, window - timedelta(days=back), status='open', minutes=20)
    add_logs(connection, window, 5, **READ)
    assert run_model_cycle(connection, CFG).scored == {'no_model': 1}  # 남은 평소 구간 2개 < 3

    connection.execute(AnomalyAlert.__table__.update().values(status='normal', reviewed_at=func.now()))
    add_logs(connection, window + timedelta(minutes=1), 1, **READ)
    assert run_model_cycle(connection, CFG).scored == {'normal': 1}


def test_history_without_sql_detail_uses_basic_features(connection, window):
    usual_history(connection, window)  # 예전 Gateway: SQL 분석 없음
    add_logs(connection, window, 60, **READ)
    assert run_model_cycle(connection, CFG).scored == {'anomalous': 1}
    [alert] = alerts(connection)
    assert alert.baseline['features'] == 'basic'
    assert alert.baseline['differences'][0]['aspect'] == '호출 수'


def test_new_table_with_mass_read(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 4, **READ)
    add_logs(connection, window + timedelta(minutes=2), 1, **sql('read', 60, ['payroll'], returned=50_000))
    assert run_model_cycle(connection, CFG).scored == {'anomalous': 1}
    [alert] = alerts(connection)
    shown = {d['aspect'] for d in alert.baseline['differences']}
    assert {'받은 행(한 번 최대)', '처음 쓴 테이블 수'} <= shown


def test_new_tables_are_counted_in_time_order(connection, window):
    """첫날 쓴 테이블은 아는 것으로 두고, 그 뒤 처음 나온 테이블만 센다."""
    day = window.date() - timedelta(days=5)

    def on(days: int, minute: int = 0):
        return datetime.combine(day + timedelta(days=days), time(10, minute), tzinfo=KST)

    add_logs(connection, on(0), 1, **sql('read', 100, ['orders'], returned=1))
    add_logs(connection, on(0, 10), 1, **sql('read', 100, ['items'], returned=1))
    add_logs(connection, on(1), 1, **sql('read', 100, ['payroll', 'other'], returned=1))
    add_logs(connection, on(2), 1, **sql('read', 100, ['payroll'], returned=1))
    history = load_history(connection, 'u1', 'a1', window.date(), CFG)
    assert [(d, w.values['new_tables']) for d, w in history.windows] == [
        (day, 0), (day, 0), (day + timedelta(days=1), 1), (day + timedelta(days=2), 0)]
    assert history.known == {'orders', 'items', 'payroll', 'other'}


def test_subjects_are_scored_separately(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    add_logs(connection, window, 5, agent='a2', **READ)  # a2는 평소 기록이 없다
    assert run_model_cycle(connection, CFG).scored == {'normal': 1, 'no_model': 1}


def test_concurrent_detector_skips(connection, postgres_engine):
    with postgres_engine.connect() as other:
        other.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': MODEL_LOCK_KEY})
        assert run_model_cycle(connection, CFG).skipped
        other.rollback()


def test_alert_api_shows_model_evidence(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    now = conn.scalar(select(func.now())).astimezone(timezone.utc)
    start = (now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0) - timedelta(minutes=40)).astimezone(KST)
    usual_history(conn, start, **READ)
    add_logs(conn, start, 5, **sql('delete', 80, ['orders'], changed=500))
    run_model_cycle(conn, CFG)
    [alert] = client.get('/api/v1/alerts?rule_id=BEHAVIOR_ANOMALY').json()['data']
    detail = client.get('/api/v1/alerts/' + alert['alert_id']).json()['data']
    assert detail['baseline']['type'] == 'model' and len(detail['events']) == 5
    assert client.patch('/api/v1/alerts/' + alert['alert_id'], json={'status': 'normal'}).status_code == 200
