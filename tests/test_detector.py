"""이상탐지기 통합 테스트 (docs/ANOMALY_DETECTION.md 11절 1–13). 실제 PostgreSQL에서 돈다."""
import statistics
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text, update

from app.db.models import AnomalyAlert, DetectorState
from app.detector.baseline import compute_baseline
from app.detector.runner import LOCK_KEY, run_cycle
from tests.factory import CFG, TODAY, add_alert, add_logs, at, history

pytestmark = pytest.mark.integration


def cycle(conn):
    return run_cycle(conn, CFG)


def alerts(conn, **where):
    query = select(AnomalyAlert).order_by(AnomalyAlert.window_start, AnomalyAlert.rule_id, AnomalyAlert.user_id)
    for name, value in where.items():
        query = query.where(getattr(AnomalyAlert, name) == value)
    return conn.execute(query).all()


def baseline(conn, user='u1', agent='a1', day=TODAY):
    return compute_baseline(conn, user, agent, day, CFG)


# ── 기준선 (1–3) ─────────────────────────────────────────

def test_baseline_values(connection):
    calls, failures = [], []
    for day in (1, 2, 3):
        add_logs(connection, at(-day, 10, 0), 1)
        add_logs(connection, at(-day, 10, 0, 30), 1, status='failure')
        add_logs(connection, at(-day, 10, 10), 4)
        add_logs(connection, at(-day, 10, 20), 6)
        calls += [2, 4, 6]
        failures += [1, 0, 0]
    add_logs(connection, at(-2, 15, 5), 1)
    calls.append(1)
    failures.append(0)

    base = baseline(connection)
    assert (base.active_windows, base.active_days, base.sufficient) == (10, 3, True)
    assert float(base.call_mean) == pytest.approx(statistics.fmean(calls))
    assert float(base.call_std) == pytest.approx(statistics.pstdev(calls))
    assert float(base.failure_mean) == pytest.approx(statistics.fmean(failures))
    assert float(base.failure_std) == pytest.approx(statistics.pstdev(failures))
    assert base.hour_days == {10: 3, 15: 1}
    assert (base.period_start, base.period_end) == (TODAY - timedelta(days=14), TODAY - timedelta(days=1))


def test_baseline_period_and_scope(connection):
    add_logs(connection, at(-14, 10), 1)             # 기준 기간 첫날: 들어감
    add_logs(connection, at(-1, 23, 59, 59), 1)      # 기준 기간 마지막 순간: 들어감
    add_logs(connection, at(-15, 23, 59, 59), 1)     # 15일 전: 빠짐
    add_logs(connection, at(0, 0, 0), 1)             # 당일: 빠짐
    add_logs(connection, at(-1, 12), 5, status='denied')  # 1계층 차단: 빠짐
    add_logs(connection, at(-1, 13), 1, user='other')     # 다른 주체: 빠짐
    base = baseline(connection)
    assert (base.active_windows, base.active_days) == (2, 2)
    assert base.hour_days == {10: 1, 23: 1}


def test_baseline_follows_review(connection):
    history(connection)
    assert baseline(connection).active_windows == 6
    alert_id = add_alert(connection, at(-1, 10))
    add_alert(connection, at(-2, 10), user='other')  # 다른 주체의 알림은 영향 없음
    assert baseline(connection).active_windows == 5  # open: 뺀다

    def review(status):
        connection.execute(update(AnomalyAlert).where(AnomalyAlert.alert_id == alert_id)
                           .values(status=status, reviewed_at=None if status == 'open' else func.now()))
        return baseline(connection).active_windows

    assert review('normal') == 6       # 정상 판정: 평소 행동으로 넣는다
    assert review('suspicious') == 5   # 이상 판정: 뺀다
    assert review('open') == 5         # 판정 취소: 뺀다


# ── 탐지 항목 (4–8) ──────────────────────────────────────

def test_call_spike_against_baseline(connection):
    history(connection, slots=((10, 0, 1), (10, 10, 3)))  # 평균 2, 표준편차 1 → 기준 max(5, 4) = 5
    add_logs(connection, at(0, 10, 30), 4)
    assert cycle(connection).created == 0
    add_logs(connection, at(0, 10, 31), 1)
    assert cycle(connection).created == 1
    [alert] = alerts(connection)
    assert (alert.rule_id, alert.event_count, alert.threshold) == ('CALL_SPIKE', 5, 5)
    assert (alert.window_start, alert.window_end) == (at(0, 10, 30), at(0, 10, 40))
    assert (alert.first_event_at, alert.last_event_at) == (at(0, 10, 30), at(0, 10, 31))
    assert alert.baseline == {'type': 'subject', 'period_start': '2026-11-17', 'period_end': '2026-11-30',
                              'active_windows': 6, 'active_days': 3, 'mean': 2.0, 'std': 1.0}
    assert alert.status == 'open'


def test_call_spike_floor(connection):
    history(connection, slots=((10, 0, 1), (10, 10, 1)))  # 표준편차 0 → 최소값 4
    add_logs(connection, at(0, 10, 30), 3)
    cycle(connection)
    assert alerts(connection) == []
    add_logs(connection, at(0, 10, 35), 1)
    cycle(connection)
    assert [(a.rule_id, a.event_count, a.threshold) for a in alerts(connection)] == [('CALL_SPIKE', 4, 4)]


def test_failure_spike(connection):
    history(connection)  # 실패 0건 → 기준 최소값 2
    first = add_logs(connection, at(0, 10, 30), 1, status='failure')[0]
    add_logs(connection, at(0, 10, 31), 3, status='failure', error_code='MCP_RESPONSE_TIMEOUT')
    add_logs(connection, at(0, 10, 33), 1, status='failure', error_code='MCP_SESSION_ENDED')
    cycle(connection)
    assert alerts(connection, rule_id='FAILURE_SPIKE') == []
    last = add_logs(connection, at(0, 10, 35), 1, status='failure', error_code='MCP_TOOL_ERROR')[0]
    cycle(connection)
    [alert] = alerts(connection, rule_id='FAILURE_SPIKE')
    assert (alert.event_count, alert.threshold, alert.first_event_at, alert.last_event_at) == (2, 2, first, last)


def test_unusual_hour(connection):
    history(connection)  # 평소 10시에만 쓴다
    add_logs(connection, at(0, 3, 10), 2)   # 03시: 처음 쓰는 시간대 → 알림
    add_logs(connection, at(0, 4, 0), 1)    # 04시: 최소 호출 수 미만
    add_logs(connection, at(0, 10, 40), 2)  # 10시: 평소 시간대
    cycle(connection)
    [alert] = alerts(connection)
    assert (alert.rule_id, alert.event_count, alert.threshold) == ('UNUSUAL_HOUR', 2, 2)
    assert (alert.window_start, alert.window_end) == (at(0, 3), at(0, 4))
    assert (alert.baseline['hour'], alert.baseline['hour_active_days']) == (3, 0)


def test_without_baseline_uses_fixed(connection):
    history(connection, days=(1,))  # 활동한 날 1일 < 2일 → 기준선 없음
    add_logs(connection, at(0, 10, 30), 5)
    add_logs(connection, at(0, 3, 0), 3)  # 기준선이 없으면 시간대는 검사하지 않는다
    add_logs(connection, at(0, 11, 0), 2, status='failure')
    cycle(connection)
    assert alerts(connection) == []
    add_logs(connection, at(0, 10, 39), 1)
    add_logs(connection, at(0, 11, 5), 1, status='failure')
    cycle(connection)
    found = [(a.rule_id, a.event_count, a.threshold, a.baseline['type']) for a in alerts(connection)]
    assert found == [('CALL_SPIKE', 6, 6, 'fixed'), ('FAILURE_SPIKE', 3, 3, 'fixed')]


def test_layer1_denials_ignored(connection):
    add_logs(connection, at(0, 10, 30), 30, status='denied')
    add_logs(connection, at(0, 3, 0), 5, status='denied', error_code='POLICY_DENY')
    result = cycle(connection)
    assert (result.logs, result.checked) == (0, 0)
    assert alerts(connection) == []


# ── 주체·처리 성질 (9–13) ─────────────────────────────────

def test_subjects_are_separate(connection):
    history(connection, agent='a2')  # a2만 기준선이 있다: 기준 4건
    add_logs(connection, at(0, 10, 30), 4, agent='a1')  # a1은 기준선 없음: 고정 6건
    add_logs(connection, at(0, 10, 31), 3, agent='a2')
    cycle(connection)
    assert alerts(connection) == []  # 합치면 7건이라 어느 기준이든 넘지만, 주체별로는 넘지 않는다
    assert baseline(connection, agent='a1').active_windows == 0
    assert baseline(connection, agent='a2').active_windows == 6


def test_idempotent(connection):
    history(connection)
    add_logs(connection, at(0, 3, 0), 2)
    add_logs(connection, at(0, 10, 30), 9)
    first = cycle(connection)
    before = alerts(connection)
    second = cycle(connection)
    assert first.created == 2 and (second.created, second.updated) == (0, 0)
    assert alerts(connection) == before


def test_late_arrival(connection):
    add_logs(connection, at(0, 10, 30), 5)
    cycle(connection)
    assert alerts(connection) == []
    add_logs(connection, at(0, 10, 39, 59), 1)  # 같은 구간의 로그가 늦게 저장됨
    cycle(connection)
    [alert] = alerts(connection)
    assert (alert.event_count, alert.last_event_at) == (6, at(0, 10, 39, 59))


def test_update_keeps_review(connection):
    add_logs(connection, at(0, 10, 30), 6)
    cycle(connection)
    [alert] = alerts(connection)
    connection.execute(update(AnomalyAlert).where(AnomalyAlert.alert_id == alert.alert_id)
                       .values(status='normal', reviewed_at=func.now()))
    add_logs(connection, at(0, 10, 38), 2)
    assert cycle(connection).updated == 1
    [after] = alerts(connection)
    assert (after.alert_id, after.event_count, after.status) == (alert.alert_id, 8, 'normal')
    assert (after.threshold, after.baseline, after.first_event_at) == (alert.threshold, alert.baseline,
                                                                         alert.first_event_at)
    assert after.last_event_at == at(0, 10, 38, 5)


def test_checkpoint_resume(connection):
    now = connection.scalar(select(func.now()))
    checkpoint = now - timedelta(minutes=10)
    connection.execute(DetectorState.__table__.insert().values(name='default', last_received_at=checkpoint))
    # 체크포인트보다 2분 전에 저장된 로그는 이미 처리된 것으로 본다
    add_logs(connection, at(0, 10, 30), 6, user='old', received_at=checkpoint - timedelta(minutes=2))
    # 체크포인트 30초 전: 겹침(60초) 안이라 다시 본다. 탐지기가 멈춘 동안 저장된 로그도 같다
    add_logs(connection, at(0, 10, 30), 6, user='late', received_at=checkpoint - timedelta(seconds=30))
    add_logs(connection, at(0, 10, 30), 6, user='new')
    result = cycle(connection)
    assert result.logs == 12
    assert [a.user_id for a in alerts(connection)] == ['late', 'new']
    assert connection.scalar(select(DetectorState.last_received_at)) == now


def test_first_run_processes_in_date_order(connection):
    """처음 켜서 쌓인 로그를 한 번에 처리해도, 앞 날짜의 알림 구간이 뒤 날짜 기준선에서 빠진다."""
    history(connection, days=(2, 3, 4))
    add_logs(connection, at(-1, 10, 0), 2)
    add_logs(connection, at(-1, 10, 20), 9)  # 어제의 급증
    add_logs(connection, at(0, 10, 30), 4)
    cycle(connection)
    found = [(a.window_start, a.rule_id) for a in alerts(connection)]
    # 어제 급증이 기준선에 들어갔다면 오늘 기준은 10건이 되어 4건으로는 알림이 나지 않는다
    assert found == [(at(-1, 10, 20), 'CALL_SPIKE'), (at(0, 10, 30), 'CALL_SPIKE')]
    assert baseline(connection).active_windows == 7


def test_concurrent_detector_skips(connection, postgres_engine):
    with postgres_engine.connect() as other, other.begin():
        other.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': LOCK_KEY})
        assert cycle(connection).skipped
    assert connection.scalar(select(func.count()).select_from(DetectorState)) == 0
