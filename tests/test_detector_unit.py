"""탐지기 설정·고정 기준 단위 테스트 (DB 불필요)."""
from datetime import date

import pytest
from pydantic import ValidationError

from app.detector.__main__ import main
from app.detector.config import DetectorSettings
from app.detector.features import Window
from app.detector.runner import History, fixed_evidence

DEFAULT = DetectorSettings(_env_file=None)
DAY = date(2026, 12, 1)


def test_defaults_match_spec():
    assert DEFAULT.model_dump() == {
        'detector_interval_seconds': 30, 'detect_timezone': 'Asia/Seoul', 'detect_lookback_hours': 48,
        'detect_baseline_days': 14, 'detect_min_active_windows': 30, 'detect_min_active_days': 3,
        'model_trees': 200, 'model_samples': 256, 'model_quantile': 0.99, 'model_outside_limit': 3.0,
        'detect_call_fixed': 60, 'detect_failure_fixed': 10,
    }


@pytest.mark.parametrize('change', [
    {'detector_interval_seconds': 0}, {'detect_timezone': ''}, {'detect_lookback_hours': 0},
    {'detect_baseline_days': 0}, {'detect_min_active_days': 15}, {'model_trees': 5},
    {'model_samples': 8}, {'model_quantile': 0.3}, {'model_outside_limit': 0}, {'detect_call_fixed': 0}, {'detect_failure_fixed': '3.5'},
])
def test_invalid_settings(change):
    with pytest.raises(ValidationError):
        DetectorSettings(_env_file=None, **change)


def test_environment(monkeypatch):
    monkeypatch.setenv('DETECT_LOOKBACK_HOURS', '')  # Compose가 미설정 값을 빈 문자열로 넘긴다
    monkeypatch.setenv('DETECT_CALL_FIXED', '7')
    monkeypatch.setenv('DETECT_METHOD', 'rules')  # 없어진 설정은 무시한다
    monkeypatch.setenv('MODEL_NEIGHBORS', '5')
    cfg = DetectorSettings(_env_file=None)
    assert (cfg.detect_lookback_hours, cfg.detect_call_fixed) == (48, 7)


def test_cli_rejects_bad_settings(monkeypatch):
    monkeypatch.setenv('DETECT_CALL_FIXED', 'abc')
    assert main(['--once']) == 2


def history(days: int) -> History:
    window = Window({'calls': 3}, frozenset(), False)
    return History([(date(2026, 11, 20 + d), window) for d in range(days)], frozenset())


def test_fixed_limits_below():
    assert fixed_evidence({'calls': 59, 'failures': 9}, history(2), DAY, DEFAULT) is None


def test_fixed_limits_over():
    evidence = fixed_evidence({'calls': 130, 'failures': 10}, history(2), DAY, DEFAULT)
    assert evidence == {
        'type': 'fixed', 'period_start': '2026-11-17', 'period_end': '2026-11-30',
        'active_windows': 2, 'active_days': 2, 'severity': 'high',
        'title': '호출 수·실패 수가 고정 기준 이상',
        'reason': '평소 기록이 모자라(활동 구간 2개, 2일) 학습 모델 대신 고정 기준과 비교.',
        'differences': [{'aspect': '호출 수', 'usual': '기준 60건', 'current': '130건'},
                        {'aspect': '실패 수', 'usual': '기준 10건', 'current': '10건'}],
    }


@pytest.mark.parametrize('calls, severity', [(60, 'low'), (90, 'medium'), (120, 'high')])
def test_fixed_limits_severity(calls, severity):
    assert fixed_evidence({'calls': calls, 'failures': 0}, history(0), DAY, DEFAULT)['severity'] == severity
