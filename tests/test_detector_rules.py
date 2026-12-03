"""탐지 항목·설정 단위 테스트 (DB 불필요)."""
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.detector import rules
from app.detector.__main__ import main
from app.detector.baseline import Baseline
from app.detector.config import DetectorSettings

DEFAULT = DetectorSettings(_env_file=None)


def baseline(sufficient=True, call=(8, 4), failure=(0, 0), hour_days=None):
    return Baseline(
        period_start=date(2026, 11, 17), period_end=date(2026, 11, 30), active_windows=86, active_days=9,
        call_mean=Decimal(call[0]), call_std=Decimal(call[1]),
        failure_mean=Decimal(failure[0]), failure_std=Decimal(failure[1]),
        hour_days=hour_days if hour_days is not None else {10: 9, 14: 7}, sufficient=sufficient)


def test_defaults_match_spec():
    assert DEFAULT.model_dump() == {
        'detect_method': 'model', 'detector_interval_seconds': 30, 'detect_timezone': 'Asia/Seoul', 'detect_baseline_days': 14,
        'detect_min_active_windows': 30, 'detect_min_active_days': 3, 'detect_sigma': 3.0,
        'detect_call_floor': 20, 'detect_call_fixed': 60, 'detect_failure_floor': 5,
        'detect_failure_fixed': 10, 'detect_hour_min_calls': 3,
        'model_neighbors': 5, 'model_quantile': 0.99, 'model_min_score': 3.0,
    }


@pytest.mark.parametrize('change', [
    {'detector_interval_seconds': 0}, {'detect_sigma': 0}, {'detect_call_floor': 0},
    {'detect_timezone': ''}, {'detect_baseline_days': 0}, {'detect_hour_min_calls': '3.5'},
    {'detect_min_active_days': 15}, {'detect_method': 'ai'}, {'model_neighbors': 0}, {'model_quantile': 0.3},
    {'model_min_score': 0},
])
def test_invalid_settings(change):
    with pytest.raises(ValidationError):
        DetectorSettings(_env_file=None, **change)


def test_environment(monkeypatch):
    monkeypatch.setenv('DETECT_SIGMA', '')  # Compose가 미설정 값을 빈 문자열로 넘긴다
    monkeypatch.setenv('DETECT_CALL_FLOOR', '7')
    cfg = DetectorSettings(_env_file=None)
    assert (cfg.detect_sigma, cfg.detect_call_floor) == (3.0, 7)


def test_cli_rejects_bad_settings(monkeypatch):
    monkeypatch.setenv('DETECT_CALL_FIXED', 'abc')
    assert main(['--once']) == 2


def test_statistical_threshold():
    assert rules.statistical_threshold(Decimal(8), Decimal(4), 3.0, 20) == 20  # 문서 4절 예시
    assert rules.statistical_threshold(Decimal(15), Decimal(5), 3.0, 20) == 30
    assert rules.statistical_threshold(Decimal(1), Decimal(0), 3.0, 20) == 20  # 표준편차 0이면 최소값
    # 부동소수로 계산하면 1.1 + 3×0.3 = 2.0000000000000004 → 3이 된다
    assert rules.statistical_threshold(Decimal('1.1'), Decimal('0.3'), 3.0, 1) == 2


def test_call_spike_with_baseline():
    assert rules.call_spike(19, baseline(), DEFAULT) is None
    finding = rules.call_spike(47, baseline(), DEFAULT)
    assert finding == rules.Finding('CALL_SPIKE', 20, {
        'type': 'subject', 'period_start': '2026-11-17', 'period_end': '2026-11-30',
        'active_windows': 86, 'active_days': 9, 'mean': 8.0, 'std': 4.0})


def test_spikes_without_baseline_use_fixed():
    base = baseline(sufficient=False)
    assert rules.call_spike(59, base, DEFAULT) is None
    finding = rules.call_spike(60, base, DEFAULT)
    assert (finding.threshold, finding.baseline['type']) == (60, 'fixed')
    assert 'mean' not in finding.baseline
    assert rules.failure_spike(9, base, DEFAULT) is None
    assert rules.failure_spike(10, base, DEFAULT).threshold == 10


def test_failure_spike_with_baseline():
    base = baseline(failure=(Decimal('0.4'), Decimal('0.5')))  # ⌈0.4 + 1.5⌉ = 2 < 최소값 5
    assert rules.failure_spike(4, base, DEFAULT) is None
    finding = rules.failure_spike(12, base, DEFAULT)
    assert (finding.rule_id, finding.threshold, finding.baseline['mean']) == ('FAILURE_SPIKE', 5, 0.4)


def test_unusual_hour():
    base = baseline()
    finding = rules.unusual_hour(5, 3, base, DEFAULT)
    assert finding.rule_id == 'UNUSUAL_HOUR' and finding.threshold == 3
    assert (finding.baseline['hour'], finding.baseline['hour_active_days']) == (3, 0)
    assert rules.unusual_hour(2, 3, base, DEFAULT) is None  # 최소 호출 수 미만
    assert rules.unusual_hour(50, 10, base, DEFAULT) is None  # 평소 쓰는 시간대
    assert rules.unusual_hour(50, 3, baseline(sufficient=False), DEFAULT) is None  # 기준선 없음
