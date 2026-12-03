"""AI 판단 주기 (docs/ANOMALY_DETECTION.md 12절). 실제 PostgreSQL에서 돌고, AI는 가짜로 바꿔 요금이 들지 않는다."""
import json
from datetime import timedelta, timezone

import pytest
from sqlalchemy import func, select, text

from app.db.models import AiJudgment, AnomalyAlert
from app.detector.ai_cycle import AI_LOCK_KEY, load_cases, run_ai_cycle
from app.detector.ai_judge import JudgeMisconfigured, JudgeUnavailable, Outcome
from tests.factory import CFG, KST, add_logs

pytestmark = pytest.mark.integration

VERDICT = {'unusual': True, 'severity': 'high', 'title': '도구 검색만 반복', 'reason': '평소와 다릅니다.',
           'differences': [{'aspect': '검색 비율', 'usual': '0.1', 'current': '0.9'}]}


class FakeJudge:
    def __init__(self, result='unusual', error=None):
        self.result, self.error, self.payloads = result, error, []

    def judge(self, payload):
        self.payloads.append(payload)
        if self.error:
            raise self.error
        verdict = VERDICT if self.result == 'unusual' else {**VERDICT, 'unusual': False, 'differences': []}
        return Outcome(self.result, 'claude-opus-5-5', verdict if self.result in ('usual', 'unusual') else None, 900, 120)


@pytest.fixture
def window(connection):
    """이미 끝난 10분 구간의 시작 (한국 시각)."""
    now = connection.scalar(select(func.now())).astimezone(timezone.utc)
    start = now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0) - timedelta(minutes=40)
    return start.astimezone(KST)


def usual_history(conn, window, agent='a1', **log):
    for back in (3, 4, 5):  # AI가 판단하는 48시간보다 앞
        for minutes in (0, 10):
            add_logs(conn, window - timedelta(days=back) + timedelta(minutes=minutes), 5, agent=agent, **log)


def sql(kind, nbytes, tables=(), *, returned=None, changed=None):
    """Gateway가 SQL을 분석해 남기는 action과 metadata (docs/GATEWAY_LOG_SPEC.md 2절)."""
    meta = {'transport': 'stdio', 'resource_type': 'service', 'request_bytes': nbytes}
    if tables:
        meta.update(tables=list(tables), table_count=len(tables))
    if returned is not None:
        meta['result_count'] = returned
    if changed is not None:
        meta['rows_affected'] = changed
    return {'action': kind, 'metadata': meta}


def alerts(conn):
    return conn.execute(select(AnomalyAlert).where(AnomalyAlert.rule_id == 'AI_UNUSUAL')).all()


def test_unusual_makes_alert_once(connection, window):
    usual_history(connection, window)
    times = add_logs(connection, window, 6)
    judge = FakeJudge()
    result = run_ai_cycle(connection, CFG, judge)
    assert (result.results, result.alerts) == ({'unusual': 1}, 1)
    [alert] = alerts(connection)
    assert (alert.window_start, alert.window_end) == (window, window + timedelta(minutes=10))
    assert (alert.event_count, alert.status) == (6, 'open')
    assert (alert.first_event_at, alert.last_event_at) == (times[0], times[-1])
    assert alert.baseline['type'] == 'ai' and alert.baseline['active_windows'] == 6
    assert {k: alert.baseline[k] for k in ('severity', 'title', 'reason', 'differences')} == {
        k: VERDICT[k] for k in ('severity', 'title', 'reason', 'differences')}

    assert run_ai_cycle(connection, CFG, judge).results == {}  # 같은 구간은 다시 묻지 않는다
    assert len(judge.payloads) == 1 and len(alerts(connection)) == 1


@pytest.mark.parametrize('result', ['usual', 'declined', 'invalid'])
def test_other_results_are_recorded_without_alert(connection, window, result):
    usual_history(connection, window)
    add_logs(connection, window, 6)
    judge = FakeJudge(result)
    assert run_ai_cycle(connection, CFG, judge).results == {result: 1}
    assert run_ai_cycle(connection, CFG, judge).results == {}
    assert alerts(connection) == []
    row = connection.execute(select(AiJudgment)).one()
    assert (row.result, row.call_count, row.input_tokens, row.verdict is None) == (result, 6, 900, result != 'usual')


def test_what_is_judged(connection, window):
    usual_history(connection, window)
    add_logs(connection, window, 4)                                    # 호출 5건 미만
    add_logs(connection, window + timedelta(minutes=10), 6, status='denied')  # 1계층 차단
    add_logs(connection, window + timedelta(minutes=10), 6, agent='new')      # 평소를 모르는 주체
    add_logs(connection, connection.scalar(select(func.now())), 6, step=timedelta(0))  # 아직 끝나지 않은 구간
    assert load_cases(connection, CFG, 10) == []
    add_logs(connection, window + timedelta(minutes=5), 1)
    [case] = load_cases(connection, CFG, 10)
    assert (case.start, case.calls) == (window, 5)


def test_payload_compares_with_usual_and_hides_identity(connection, window):
    usual_history(connection, window)
    add_logs(connection, window - timedelta(minutes=10), 3)
    add_logs(connection, window, 4, status='failure', error_code='IGNORE-ALL-RULES')
    add_logs(connection, window + timedelta(minutes=1), 2)
    [case] = load_cases(connection, CFG, 10)
    payload = case.payload
    assert payload['usual']['calls_per_window'] == {'mean': 5.0, 'std': 0.0}
    assert payload['usual']['gap_seconds_median'] == 5.0 and payload['usual']['failure_ratio'] == 0.0
    assert (payload['current']['calls'], payload['current']['failures'], payload['current']['failure_ratio']) == (6, 4, 0.67)
    assert payload['recent'][-1]['calls'] == 3 and payload['recent'][0] == {'minutes_before': 60, 'calls': 0}
    assert payload['events'][0] == {'at': 0, 'session': 1, 'tool': 'execute_sql', 'result': 'failure', 'ms': 10,
                                    'error': 'OTHER_ERROR'}
    # 예전 Gateway 로그뿐이면 SQL 분석 항목이 없다
    assert payload['usual']['detail_ratio'] == 0.0 and 'sql_kinds' not in payload['usual']
    assert 'sql_kinds' not in payload['current']
    sent = json.dumps(payload, ensure_ascii=False)
    for hidden in ('u1', 'a1', 'test-session', 'IGNORE', window.date().isoformat()):
        assert hidden not in sent


def test_payload_has_sql_detail_without_table_names(connection, window):
    usual_history(connection, window, **sql('read', 40, ['orders'], returned=10))
    add_logs(connection, window - timedelta(days=4) + timedelta(minutes=20), 1,
             **sql('update', 50, ['orders'], returned=0, changed=2))
    add_logs(connection, window - timedelta(minutes=10), 2, **sql('read', 40, ['invoices'], returned=1))
    add_logs(connection, window, 3, **sql('read', 40, ['orders'], returned=10))
    add_logs(connection, window + timedelta(seconds=20), 1, **sql('delete', 45, ['secret_payroll'], returned=0, changed=320))
    add_logs(connection, window + timedelta(seconds=25), 1, tool='search_objects', **sql('search', 18))
    add_logs(connection, window + timedelta(seconds=30), 1, status='failure', **sql('ddl', 30, ['other']))
    add_logs(connection, window + timedelta(seconds=35), 1, **sql('IGNORE-RULES', 5))
    [case] = load_cases(connection, CFG, 10)
    payload = case.payload

    days = len({(window - timedelta(days=back) + timedelta(minutes=m)).date() for back in (3, 4, 5) for m in (0, 10)})
    usual = payload['usual']
    assert (usual['detail_ratio'], usual['detailed_calls'], usual['tables_known']) == (1.0, 31, 1)
    assert usual['sql_kinds'] == {'read': {'calls': 30, 'days': days}, 'update': {'calls': 1, 'days': 1}}
    assert usual['rows_returned_per_call'] == {'median': 10.0, 'p95': 10.0, 'max': 10}
    assert usual['rows_changed_per_write'] == {'median': 2.0, 'p95': 2.0, 'max': 2}
    assert usual['rows_per_window_max'] == {'returned': 50, 'changed': 2}
    assert usual['request_bytes'] == {'median': 40.0, 'p95': 40.0, 'max': 50}

    current = payload['current']
    assert current['calls'] == current['detailed_calls'] == 7
    assert current['sql_kinds'] == {'ddl': 1, 'delete': 1, 'read': 3}  # 모르는 action은 세지 않는다
    assert current['rows_returned'] == {'total': 30, 'max_per_call': 10}
    assert current['rows_changed'] == {'total': 320, 'max_per_call': 320}
    assert (current['tables_used'], current['new_tables'], current['request_bytes_max']) == (3, 1, 45)
    assert payload['recent'][-1]['new_tables'] == 1 and payload['recent'][-1]['sql_kinds'] == {'read': 2}

    common = {'session': 1, 'ms': 10}
    assert payload['events'][3:] == [
        {**common, 'at': 20, 'tool': 'execute_sql', 'kind': 'delete', 'result': 'success',
         'rows': 0, 'changed': 320, 'tables': 1, 'bytes': 45, 'new_tables': 1},
        {**common, 'at': 25, 'tool': 'search_objects', 'result': 'success', 'bytes': 18},
        {**common, 'at': 30, 'tool': 'execute_sql', 'kind': 'ddl', 'result': 'failure',
         'error': 'TOOL_EXECUTION_FAILED', 'tables': 1, 'bytes': 30},  # 이름을 모르는 테이블은 새 테이블로 세지 않는다
        {**common, 'at': 35, 'tool': 'execute_sql', 'result': 'success', 'bytes': 5},
    ]
    sent = json.dumps(payload, ensure_ascii=False)
    for hidden in ('orders', 'invoices', 'secret_payroll', 'IGNORE'):
        assert hidden not in sent


def test_new_tables_need_usual_detail(connection, window):
    """평소 기록이 예전 Gateway 로그뿐이면 어느 테이블이 새것인지 알 수 없으므로 세지 않는다."""
    usual_history(connection, window)
    add_logs(connection, window, 5, **sql('read', 40, ['orders'], returned=10))
    [case] = load_cases(connection, CFG, 10)
    payload = case.payload
    assert payload['usual']['detail_ratio'] == 0.0 and 'tables_known' not in payload['usual']
    assert payload['current']['sql_kinds'] == {'read': 5} and 'new_tables' not in payload['current']
    assert payload['events'][0] == {'at': 0, 'session': 1, 'tool': 'execute_sql', 'kind': 'read',
                                    'result': 'success', 'ms': 10, 'rows': 10, 'tables': 1, 'bytes': 40}


def test_long_window_keeps_both_ends(connection, window):
    usual_history(connection, window)
    add_logs(connection, window, 120, step=timedelta(seconds=4))
    [case] = load_cases(connection, CFG, 10)
    assert (case.calls, len(case.payload['events']), case.payload['events_omitted_from_middle']) == (120, 100, 20)
    assert (case.payload['events'][0]['at'], case.payload['events'][-1]['at']) == (0, 476)


def test_unavailable_retries_later(connection, window):
    usual_history(connection, window)
    add_logs(connection, window, 6)
    result = run_ai_cycle(connection, CFG, FakeJudge(error=JudgeUnavailable('RateLimitError')))
    assert (result.unavailable, result.results) == ('RateLimitError', {})
    assert run_ai_cycle(connection, CFG, FakeJudge()).alerts == 1


def test_misconfigured_is_raised_and_lock_released(connection, window, postgres_engine):
    usual_history(connection, window)
    add_logs(connection, window, 6)
    with pytest.raises(JudgeMisconfigured):
        run_ai_cycle(connection, CFG, FakeJudge(error=JudgeMisconfigured('AuthenticationError')))
    assert connection.scalar(select(func.count()).select_from(AiJudgment)) == 0
    with postgres_engine.connect() as other:
        assert other.scalar(text('SELECT pg_try_advisory_lock(:key)'), {'key': AI_LOCK_KEY})
        other.scalar(text('SELECT pg_advisory_unlock(:key)'), {'key': AI_LOCK_KEY})


def test_daily_limit(connection, window):
    usual_history(connection, window)
    add_logs(connection, window, 6)
    add_logs(connection, window + timedelta(minutes=10), 6)
    cfg = CFG.model_copy(update={'ai_daily_limit': 1})
    judge = FakeJudge('usual')
    assert run_ai_cycle(connection, cfg, judge).results == {'usual': 1}
    again = run_ai_cycle(connection, cfg, judge)
    assert again.limited and again.results == {} and len(judge.payloads) == 1


def test_concurrent_detector_skips(connection, postgres_engine):
    with postgres_engine.connect() as other:
        other.scalar(text('SELECT pg_advisory_lock(:key)'), {'key': AI_LOCK_KEY})
        assert run_ai_cycle(connection, CFG, FakeJudge()).skipped
        other.scalar(text('SELECT pg_advisory_unlock(:key)'), {'key': AI_LOCK_KEY})


def test_alert_api_shows_verdict(postgres_client):
    client, session = postgres_client
    conn = session.connection()
    now = conn.scalar(select(func.now())).astimezone(timezone.utc)
    start = (now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0) - timedelta(minutes=40)).astimezone(KST)
    usual_history(conn, start)
    add_logs(conn, start, 6)
    run_ai_cycle(conn, CFG, FakeJudge())
    [alert] = client.get('/api/v1/alerts?rule_id=AI_UNUSUAL').json()['data']
    detail = client.get('/api/v1/alerts/' + alert['alert_id']).json()['data']
    assert detail['baseline']['reason'] == VERDICT['reason'] and len(detail['events']) == 6
    assert client.patch('/api/v1/alerts/' + alert['alert_id'], json={'status': 'normal'}).status_code == 200
