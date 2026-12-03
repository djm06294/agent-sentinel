"""탐지 항목 (docs/ANOMALY_DETECTION.md 4절). 값과 기준선만 받는 순수 함수다."""
import math
from dataclasses import dataclass
from decimal import Decimal

from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL, Baseline
from app.detector.config import DetectorSettings

CALL_SPIKE = 'CALL_SPIKE'
FAILURE_SPIKE = 'FAILURE_SPIKE'
UNUSUAL_HOUR = 'UNUSUAL_HOUR'
BEHAVIOR_ANOMALY = 'BEHAVIOR_ANOMALY'  # 학습 모델이 평소와 다르다고 본 10분 구간 (model_cycle.py)

# 항목마다 세는 로그 (behavior_logs 별칭 l). 알림 상세의 근거 로그도 이 조건으로 다시 조회한다.
COUNTED_SQL = {
    CALL_SPIKE: ALLOWED_SQL,
    FAILURE_SPIKE: f'{ALLOWED_SQL} AND {FAILURE_SQL}',
    UNUSUAL_HOUR: ALLOWED_SQL,
    BEHAVIOR_ANOMALY: ALLOWED_SQL,
}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    threshold: int
    baseline: dict  # 알림에 남길 판단 근거


def statistical_threshold(mean: Decimal, std: Decimal, sigma: float, floor: int) -> int:
    """max(⌈평균 + sigma×표준편차⌉, 최소값). Decimal로 계산해 8 + 3×4 같은 경계가 21로 밀리지 않게 한다."""
    return max(math.ceil(mean + Decimal(str(sigma)) * std), floor)


def _number(value: Decimal) -> float:
    return round(float(value), 3)


def _spike(rule_id: str, count: int, mean: Decimal, std: Decimal, floor: int, fixed: int,
           base: Baseline, cfg: DetectorSettings) -> Finding | None:
    if base.sufficient:
        threshold = statistical_threshold(mean, std, cfg.detect_sigma, floor)
        evidence = {'type': 'subject', **base.summary(), 'mean': _number(mean), 'std': _number(std)}
    else:
        threshold = fixed
        evidence = {'type': 'fixed', **base.summary()}
    return Finding(rule_id, threshold, evidence) if count >= threshold else None


def call_spike(calls: int, base: Baseline, cfg: DetectorSettings) -> Finding | None:
    """10분 구간 호출 수가 평소보다 크게 많다."""
    return _spike(CALL_SPIKE, calls, base.call_mean, base.call_std,
                  cfg.detect_call_floor, cfg.detect_call_fixed, base, cfg)


def failure_spike(failures: int, base: Baseline, cfg: DetectorSettings) -> Finding | None:
    """10분 구간 실패 수가 평소보다 크게 많다."""
    return _spike(FAILURE_SPIKE, failures, base.failure_mean, base.failure_std,
                  cfg.detect_failure_floor, cfg.detect_failure_fixed, base, cfg)


def unusual_hour(calls: int, hour: int, base: Baseline, cfg: DetectorSettings) -> Finding | None:
    """기준 기간에 한 번도 쓰지 않던 시간대(현지 시각)에 호출했다. 기준선이 없으면 평소를 모르므로 검사하지 않는다."""
    if not base.sufficient or base.hour_days.get(hour, 0) > 0 or calls < cfg.detect_hour_min_calls:
        return None
    evidence = {'type': 'subject', **base.summary(), 'hour': hour, 'hour_active_days': 0}
    return Finding(UNUSUAL_HOUR, cfg.detect_hour_min_calls, evidence)
