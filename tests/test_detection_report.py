"""탐지 설정 조정 리포트 (tools/detection_report.py, D-07). 실제 PostgreSQL에서 돈다."""
from datetime import timedelta

import pytest

from app.detector.runner import run_cycle
from tests.factory import CFG, READ, TODAY, add_logs, finished_window, sql, usual_history
from tools.detection_report import collect, render

pytestmark = pytest.mark.integration


def test_report(connection):
    window = finished_window(connection)
    day = window.date()
    usual_history(connection, window, **READ)  # u1: 3일, 구간 6개, 구간당 5건
    add_logs(connection, window, 4, **READ)
    add_logs(connection, window + timedelta(minutes=1), 1, **sql('delete', 80, ['orders'], changed=500))
    add_logs(connection, window, 7, user='u2')  # 평소 기록 없음: 7건 ≥ 고정 기준 6건
    add_logs(connection, window, 5, user='u3', status='denied')  # 1계층 차단: 리포트에서 빠짐
    run_cycle(connection, CFG)

    report = collect(connection, day - timedelta(days=5), day, CFG.detect_timezone)
    activity = report.activity[('u1', 'a1')]
    assert (activity.days, activity.windows, activity.call_max, activity.failure_max) == (4, 7, 5, 0)
    assert ('u3', 'a1') not in report.activity
    u1, u2 = report.scores[('u1', 'a1')], report.scores[('u2', 'a1')]
    assert (u1.normal, u1.anomalous, u1.no_model, u1.threshold_p50) == (0, 1, 0, 3.0)
    assert (u2.no_model, u2.score_max) == (1, None)
    assert report.alerts[('u1', 'a1')][day] == {'BEHAVIOR_ANOMALY': {'open': 1}}

    text = render(report, CFG)
    assert 'u1 / a1: 활동 4일·7구간' in text
    assert 'u1 / a1: 정상 0, 벗어남 1, 모델 없음 0 | 점수 중앙값' in text
    assert 'u2 / a1: 정상 0, 벗어남 0, 모델 없음 1 | 점수 없음' in text
    assert f'{day}: 1건 (BEHAVIOR_ANOMALY=1) [open=1]\n' in text  # 하루 1건은 목표 안


def test_report_empty(connection):
    text = render(collect(connection, TODAY, TODAY, CFG.detect_timezone), CFG)
    assert '기간 안에 허용된 호출이 없습니다.' in text and '기간 안에 잰 구간이 없습니다.' in text
    assert '기간 안에 알림이 없습니다.' in text
