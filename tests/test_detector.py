"""이상탐지 주기 (docs/ANOMALY_DETECTION.md 3–5절). 실제 PostgreSQL에서 돈다."""
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import func, select, text, update

from app.db.models import AnomalyAlert, WindowScore
from app.detector.runner import LOCK_KEY, load_history, run_cycle
from tests.factory import (CFG, KST, READ, TODAY, add_alert, add_logs, at, finished_window, sql,
                           usual_history)

pytestmark = pytest.mark.integration


@pytest.fixture
def window(connection):
    return finished_window(connection)


def cycle(conn, cfg=CFG):
    return run_cycle(conn, cfg)


def alerts(conn):
    return conn.execute(select(AnomalyAlert).order_by(AnomalyAlert.window_start, AnomalyAlert.user_id)).all()


def scores(conn):
    return conn.execute(select(WindowScore).order_by(WindowScore.window_start, WindowScore.agent_id)).all()


# ── 학습 모델 ───────────────────────────────────────────

def test_first_delete_makes_alert_once(connection, window):
    usual_history(connection, window, **READ)
    times = add_logs(connection, window, 4, **READ)
    times += add_logs(connection, window + timedelta(minutes=1), 1, **sql('delete', 80, ['orders'], changed=500))

    result = cycle(connection)
    assert (result.scored, result.created) == ({'anomalous': 1}, 1)
    [alert] = alerts(connection)
    assert alert.rule_id == 'BEHAVIOR_ANOMALY'
    assert (alert.window_start, alert.window_end) == (window, window + timedelta(minutes=10))
    assert (alert.event_count, alert.threshold, alert.status) == (5, 1, 'open')
    assert (alert.first_event_at, alert.last_event_at) == (times[0], times[-1])
    base = alert.baseline
    assert (base['type'], base['model'], base['features']) == ('model', 'iforest-v1', 'sql')
    assert (base['active_windows'], base['active_days']) == (6, 3)
    assert base['score'] > base['threshold'] == 1.0
    assert base['outside'] > base['outside_limit'] == 3.0 and 0 < base['isolation'] < 1
    assert {'aspect': '삭제(DELETE)', 'usual': '0건', 'current': '1건'} in base['differences']
    assert {d['aspect'] for d in base['differences']} >= {'바뀐 행(합계)', '바뀐 행(한 번 최대)'}
    assert base['title'].endswith('평소와 다름') and '학습한 모델' in base['reason']
    assert 'orders' not in str(base)  # 테이블 이름은 알림에 남기지 않는다

    [score] = scores(connection)
    assert (score.result, score.call_count, round(score.score, 2)) == ('anomalous', 5, base['score'])
    assert cycle(connection).scored == {}  # 같은 구간은 다시 재지 않는다
    assert len(alerts(connection)) == 1


def test_usual_window_is_recorded_as_normal(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    assert cycle(connection).scored == {'normal': 1}
    [score] = scores(connection)
    assert score.result == 'normal' and score.score <= score.threshold == 1.0
    assert alerts(connection) == []


def test_history_without_sql_detail_uses_basic_features(connection, window):
    usual_history(connection, window)  # 예전 Gateway: SQL 분석 없음
    add_logs(connection, window, 60, **READ)
    assert cycle(connection).scored == {'anomalous': 1}
    [alert] = alerts(connection)
    assert alert.baseline['features'] == 'basic'
    assert alert.baseline['differences'][0]['aspect'] == '호출 수'


def test_new_table_with_mass_read(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 4, **READ)
    add_logs(connection, window + timedelta(minutes=2), 1, **sql('read', 60, ['payroll'], returned=50_000))
    assert cycle(connection).scored == {'anomalous': 1}
    [alert] = alerts(connection)
    shown = {d['aspect'] for d in alert.baseline['differences']}
    assert {'받은 행(한 번 최대)', '처음 쓴 테이블 수'} <= shown


# ── 평소 기록이 모자랄 때: 고정 기준 ───────────────────────

def test_without_history_uses_fixed_limits(connection, window):
    """모델을 만들 수 없으면 호출 수·실패 수만 고정 기준(CFG: 6건, 3건)과 비교한다."""
    add_logs(connection, window, 5, **sql('delete', 80, ['orders'], changed=500))
    add_logs(connection, window, 2, agent='a2', status='failure')
    add_logs(connection, window, 2, agent='a2', status='failure', error_code='MCP_RESPONSE_TIMEOUT')
    assert cycle(connection).scored == {'no_model': 2}  # a1: 5건 < 6, a2: 4건, 실패 2건 < 3 (타임아웃은 세지 않음)
    assert [(s.result, s.score, s.threshold) for s in scores(connection)] == [('no_model', None, None)] * 2
    assert alerts(connection) == []

    add_logs(connection, window + timedelta(minutes=5), 7)                      # a1: 12건
    add_logs(connection, window + timedelta(minutes=5), 1, agent='a2', status='failure')  # a2: 실패 3건
    result = cycle(connection)
    assert (result.scored, result.created) == ({'no_model': 2}, 2)
    found = {a.agent_id: a.baseline for a in alerts(connection)}
    assert found['a1']['type'] == 'fixed' and found['a1']['title'] == '호출 수가 고정 기준 이상'
    assert found['a1']['differences'] == [{'aspect': '호출 수', 'usual': '기준 6건', 'current': '12건'}]
    assert (found['a1']['severity'], found['a1']['active_windows'], found['a1']['active_days']) == ('high', 0, 0)
    assert '평소 기록이 모자라' in found['a1']['reason']
    assert found['a2']['differences'] == [{'aspect': '실패 수', 'usual': '기준 3건', 'current': '3건'}]
    assert found['a2']['severity'] == 'low'


def test_fixed_limits_only_until_history_is_enough(connection, window):
    """평소 기록이 충분하면 고정 기준을 넘어도 모델로 본다. 평소 10분에 8건 쓰는 주체의 8건은 정상이다."""
    usual_history(connection, window, **READ)
    for back in (3, 4, 5):  # 평소 구간을 8건으로
        add_logs(connection, window - timedelta(days=back) + timedelta(minutes=1), 3, **READ)
    add_logs(connection, window, 8, **READ)
    assert cycle(connection).scored == {'normal': 1}
    assert alerts(connection) == []


# ── 학습 데이터 ─────────────────────────────────────────

def test_history_period_and_scope(connection):
    """TODAY를 잴 때 학습에 쓰는 구간: 직전 14일, 허용된 호출, 같은 주체만."""
    add_logs(connection, at(-14, 10), 1)              # 기준 기간 첫날: 들어감
    add_logs(connection, at(-1, 23, 59, 59), 1)       # 기준 기간 마지막 순간: 들어감
    add_logs(connection, at(-15, 23, 59, 59), 1)      # 15일 전: 빠짐
    add_logs(connection, at(0, 0, 0), 1)              # 당일: 빠짐
    add_logs(connection, at(-1, 12), 5, status='denied')   # 1계층 차단: 빠짐
    add_logs(connection, at(-1, 13), 1, user='other')      # 다른 주체: 빠짐
    history = load_history(connection, 'u1', 'a1', TODAY, CFG)
    assert [(day, w.values['calls'], w.values['hour']) for day, w in history.windows] == [
        (TODAY - timedelta(days=14), 1, 10.0), (TODAY - timedelta(days=1), 1, 23 + 50 / 60)]


def test_open_alert_windows_are_not_learned(connection, window):
    """열려 있거나 의심으로 판정된 구간은 평소 행동으로 배우지 않는다. 정상으로 판정된 구간은 배운다."""
    usual_history(connection, window, **READ)
    add_alert(connection, window - timedelta(days=3), status='open', minutes=20)
    add_alert(connection, window - timedelta(days=4), status='suspicious', minutes=20)
    add_alert(connection, window - timedelta(days=4), user='other', minutes=20)  # 다른 주체의 알림은 영향 없음
    add_logs(connection, window, 5, **READ)
    assert cycle(connection).scored == {'no_model': 1}  # 남은 평소 구간 2개(1일) < 3개·2일

    connection.execute(update(AnomalyAlert).values(status='normal', reviewed_at=func.now()))
    add_logs(connection, window + timedelta(minutes=1), 1, **READ)
    assert cycle(connection).scored == {'normal': 1}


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


# ── 처리 성질 ───────────────────────────────────────────

def test_late_logs_are_scored_again_and_review_is_kept(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    assert cycle(connection).scored == {'normal': 1}

    add_logs(connection, window + timedelta(minutes=5), 1, **sql('delete', 80, ['orders'], changed=500))
    result = cycle(connection)
    assert (result.scored, result.created) == ({'anomalous': 1}, 1)
    [score] = scores(connection)
    assert (score.result, score.call_count) == ('anomalous', 6)
    [alert] = alerts(connection)
    connection.execute(update(AnomalyAlert).values(status='normal', reviewed_at=func.now()))

    last = add_logs(connection, window + timedelta(minutes=6), 2, **READ)[-1]
    result = cycle(connection)
    assert (result.created, result.updated) == (0, 1)  # 알림은 그대로 두고 건수만 고친다
    [after] = alerts(connection)
    assert (after.alert_id, after.event_count, after.last_event_at) == (alert.alert_id, 8, last)
    assert (after.status, after.baseline, after.first_event_at) == ('normal', alert.baseline, alert.first_event_at)


def test_unfinished_and_old_windows_are_not_scored(connection, window):
    now = connection.scalar(select(func.now())).astimezone(KST)
    add_logs(connection, now - timedelta(seconds=30), 1, **READ)          # 아직 끝나지 않은 구간
    add_logs(connection, window - timedelta(hours=49), 5, **READ)        # 48시간보다 오래된 구간
    assert cycle(connection).scored == {}
    # 쌓아 둔 로그를 다시 잴 때는 DETECT_LOOKBACK_HOURS를 늘린다
    assert cycle(connection, CFG.model_copy(update={'detect_lookback_hours': 72})).scored == {'no_model': 1}


def test_layer1_denials_ignored(connection, window):
    add_logs(connection, window, 30, status='denied')
    add_logs(connection, window, 5, status='denied', error_code='POLICY_DENY', user='u2')
    assert cycle(connection).scored == {}
    assert alerts(connection) == []


def test_subjects_are_scored_separately(connection, window):
    usual_history(connection, window, **READ)
    add_logs(connection, window, 5, **READ)
    add_logs(connection, window, 5, agent='a2', **READ)  # a2는 평소 기록이 없고 5건 < 고정 기준 6건
    assert cycle(connection).scored == {'normal': 1, 'no_model': 1}
    assert alerts(connection) == []  # 합치면 10건이지만 주체마다 따로 본다


def test_backlog_alerts_are_left_out_of_later_days(connection, window):
    """밀린 구간을 한 주기에 재도, 앞 날짜에 만든 알림 구간은 뒤 날짜의 학습에서 빠진다."""
    usual_history(connection, window, **READ)
    yesterday = window - timedelta(days=1)
    add_logs(connection, yesterday, 4, **READ)
    add_logs(connection, yesterday + timedelta(minutes=1), 1, **sql('delete', 80, ['orders'], changed=500))
    add_logs(connection, window, 4, **READ)
    add_logs(connection, window + timedelta(minutes=1), 1, **sql('delete', 80, ['orders'], changed=500))
    result = cycle(connection)
    # 어제의 DELETE가 평소로 학습됐다면 오늘의 DELETE는 처음이 아니다
    assert (result.scored, result.created) == ({'anomalous': 2}, 2)
    assert [a.window_start for a in alerts(connection)] == [yesterday, window]


def test_concurrent_detector_skips(connection, postgres_engine):
    with postgres_engine.connect() as other:
        other.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': LOCK_KEY})
        assert cycle(connection).skipped
        other.rollback()


def test_alert_api_shows_model_evidence(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    start = finished_window(conn)
    usual_history(conn, start, **READ)
    add_logs(conn, start, 5, **sql('delete', 80, ['orders'], changed=500))
    run_cycle(conn, CFG)
    [alert] = client.get('/api/v1/alerts?rule_id=BEHAVIOR_ANOMALY').json()['data']
    detail = client.get('/api/v1/alerts/' + alert['alert_id']).json()['data']
    assert detail['baseline']['type'] == 'model' and len(detail['events']) == 5
    assert client.patch('/api/v1/alerts/' + alert['alert_id'], json={'status': 'normal'}).status_code == 200
