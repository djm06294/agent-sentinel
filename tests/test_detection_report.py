"""기준값 조정 리포트 (tools/detection_report.py, D-07). 실제 PostgreSQL에서 돈다."""
from datetime import timedelta

import pytest

from app.detector.runner import run_cycle
from tests.factory import CFG, TODAY, add_logs, at, history
from tools.detection_report import collect, render

pytestmark = pytest.mark.integration


def test_report(connection):
    history(connection, slots=((10, 0, 1), (10, 10, 3)))  # 3일, 구간당 1·3건
    add_logs(connection, at(-1, 14, 0), 1, status='failure')
    add_logs(connection, at(0, 10, 30), 9)  # 오늘 급증
    add_logs(connection, at(0, 3, 0), 2)    # 오늘 새벽
    add_logs(connection, at(0, 11, 0), 5, status='denied')  # 1계층 차단: 리포트에서 빠짐
    run_cycle(connection, CFG)

    report = collect(connection, TODAY - timedelta(days=3), TODAY, CFG.detect_timezone)
    activity = report.activity[('u1', 'a1')]
    assert (activity.days, activity.windows, activity.call_max, activity.failure_max) == (4, 9, 9, 1)
    assert activity.hours == [3, 10, 14]
    assert report.alerts[('u1', 'a1')][TODAY] == {'CALL_SPIKE': {'open': 1}, 'UNUSUAL_HOUR': {'open': 1}}

    text = render(report, CFG)
    assert 'u1 / a1: 활동 4일·9구간, 시간대 03,10,14' in text
    assert f'{TODAY}: 2건 (CALL_SPIKE=1 UNUSUAL_HOUR=1) [open=2]  ← 목표 초과' in text
    # 구간 호출 [1,3]×3 + 1, 9, 2 → 평균 2.67, 표준편차 2.40 → ⌈9.87⌉ = 10. 실패 평균 0.11, 표준편차 0.31 → 2
    assert 'u1 / a1: 호출 기준 10, 실패 기준 2\n' in text


def test_report_empty(connection):
    text = render(collect(connection, TODAY, TODAY, CFG.detect_timezone), CFG)
    assert '기간 안에 허용된 호출이 없습니다.' in text and '기간 안에 알림이 없습니다.' in text
