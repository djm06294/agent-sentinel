"""평소 행동 학습 모델과 구간 특징 단위 테스트 (docs/ANOMALY_DETECTION.md 4절, DB 불필요)."""
from types import SimpleNamespace

import pytest

from app.detector.features import BASIC, FEATURES, window_features
from app.detector.model import BehaviorModel, Verdict


def usual(i: int) -> dict[str, float]:
    """평소 구간: 10시·14시대에 5–9건 조회, 가끔 실패·구조 검색."""
    calls = 5 + i % 5
    values = {f.name: 0.0 for f in FEATURES}
    values.update(calls=calls, failures=float(i % 7 == 0), searches=float(i % 3 == 0), duration_ms=40 + i % 4 * 5,
                  hour=(10 if i % 2 == 0 else 14) + (i % 6) * 10 / 60, sql_read=calls,
                  rows_returned=calls * 10 + i % 9, rows_returned_max=12 + i % 9, tables_used=1 + i % 3,
                  request_bytes_max=100 + i % 5 * 10)
    return values


def model(windows=None, features=FEATURES, **options) -> BehaviorModel:
    settings = {'trees': 200, 'samples': 256, 'quantile': 0.99, 'outside_limit': 3.0, **options}
    return BehaviorModel(features, windows or [usual(i) for i in range(40)], **settings)


def aspects(verdict: Verdict) -> list[str]:
    return [d.aspect for d in verdict.differences]


def test_new_mix_of_usual_values_is_normal():
    verdict = model().judge(usual(101))  # 학습에 없던 조합이지만 값 하나하나는 평소 범위
    assert not verdict.anomalous
    assert verdict.outside == 0 and verdict.score < verdict.threshold == 1.0


def test_first_ever_delete_is_anomalous():
    window = {**usual(4), 'sql_delete': 1, 'rows_changed': 1, 'rows_changed_max': 1}
    verdict = model().judge(window)
    assert verdict.anomalous and verdict.outside > verdict.outside_limit
    assert aspects(verdict)[0] == '삭제(DELETE)'
    assert verdict.differences[0].as_dict() == {'aspect': '삭제(DELETE)', 'usual': '0건', 'current': '1건'}


def test_isolation_forest_alone_misses_values_never_seen():
    """Isolation Forest는 평소 범위 안에서만 나누므로 처음 보는 값은 고립 점수로 못 잡는다. 범위 밖 점수가 잡는다."""
    window = {**usual(4), 'sql_delete': 1, 'rows_changed': 500, 'rows_changed_max': 500}
    verdict = model(outside_limit=100).judge(window)
    assert verdict.isolation < verdict.isolation_limit and not verdict.anomalous
    assert model().judge(window).anomalous


def test_unusual_hour_is_anomalous_and_explained():
    verdict = model().judge({**usual(0), 'hour': 3.0})
    assert verdict.anomalous
    [hour] = [d for d in verdict.differences if d.aspect == '시간대']
    assert hour.usual == '주로 10·14시' and hour.current == '03시'


def test_mass_read_is_explained_with_usual_range():
    verdict = model().judge({**usual(2), 'rows_returned': 50_070, 'rows_returned_max': 50_000})
    assert verdict.anomalous and verdict.severity == 'high'
    shown = {d.aspect: (d.usual, d.current) for d in verdict.differences}
    assert shown['받은 행(한 번 최대)'] == ('보통 16행, 최대 20행', '50,000행')


def test_small_changes_do_not_alert():
    verdict = model().judge({**usual(1), 'calls': 12, 'sql_read': 12, 'rows_returned': 120})
    assert not verdict.anomalous


def test_isolation_limit_follows_usual_spread():
    """고립 기준은 평소 구간의 고립 점수 분포에서 정하고, 0.5보다 낮아지지 않는다."""
    windows = [usual(i) for i in range(40)]
    limits = [model(windows, quantile=q).isolation_limit for q in (0.5, 0.9, 1.0)]
    assert 0.5 <= limits[0] < limits[1] < limits[2]


def test_same_input_gives_same_score():
    window = {**usual(3), 'calls': 30, 'sql_read': 30}
    assert model().judge(window) == model().judge(window)


def test_basic_features_ignore_sql_values():
    basic = model(features=BASIC)
    assert not basic.judge({**usual(4), 'sql_delete': 5}).anomalous
    assert basic.judge({**usual(4), 'calls': 80}).anomalous


def test_needs_two_windows():
    assert not model([usual(0), usual(1)]).judge(usual(0)).anomalous
    with pytest.raises(ValueError):
        model([usual(0)])


@pytest.mark.parametrize('isolation, outside, score, severity', [
    (0.55, 3.3, 1.1, 'low'), (0.4, 4.5, 1.5, 'medium'), (1.0, 0.0, 2.0, 'high')])
def test_score_and_severity(isolation, outside, score, severity):
    verdict = Verdict(isolation, 0.5, outside, 3.0, [])
    assert verdict.score == pytest.approx(score) and verdict.anomalous and verdict.severity == severity


def row(action='read', *, tool='execute_sql', failed=False, ms=10, **meta):
    return SimpleNamespace(tool_name=tool, failed=failed, duration_ms=ms, action=action, meta=meta)


def test_window_features_with_sql_detail():
    rows = [
        row(request_bytes=90, tables=['orders'], table_count=1, result_count=3, ms=10),
        row(request_bytes=120, tables=['orders', 'payroll'], table_count=2, result_count=40, ms=30),
        row('delete', request_bytes=60, tables=['other'], table_count=1, rows_affected=7, ms=20),
        row('read', tool='search_objects', failed=True, request_bytes=10, ms=50),
    ]
    window = window_features(rows, 14.5, known={'orders'})
    assert window.detailed and window.tables == {'orders', 'payroll', 'other'}
    values = window.values
    assert (values['calls'], values['failures'], values['searches'], values['hour']) == (4, 1, 1, 14.5)
    assert values['duration_ms'] == 25
    assert (values['sql_read'], values['sql_delete'], values['sql_insert']) == (3, 1, 0)
    assert (values['rows_returned'], values['rows_returned_max']) == (43, 40)
    assert (values['rows_changed'], values['rows_changed_max']) == (7, 7)
    assert values['tables_used'] == 3
    assert values['new_tables'] == 1  # payroll만. 'other'는 어떤 테이블인지 모르므로 세지 않는다
    assert values['request_bytes_max'] == 120


def test_window_without_sql_detail_has_basic_values_only():
    window = window_features([row('tool_call'), row(request_bytes=10)], 9.0, known=set())
    assert not window.detailed and window.tables == frozenset()
    assert set(window.values) == {f.name for f in BASIC}


@pytest.mark.parametrize('meta', [{'request_bytes': -1}, {'request_bytes': True}, {'request_bytes': '10'}])
def test_malformed_detail_is_not_detail(meta):
    assert not window_features([row(**meta)], 9.0, known=set()).detailed
