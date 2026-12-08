"""이상탐지기 설정 (docs/ANOMALY_DETECTION.md 10절).

환경변수 이름이 곧 필드 이름이다. 비어 있는 값은 기본값을 쓴다(Compose가 미설정 변수를 빈 값으로 넘긴다).
잘못된 값이면 생성할 때 ValidationError가 나고, 탐지기는 시작하지 않는다.
"""
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DetectorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', env_ignore_empty=True)

    detector_interval_seconds: int = Field(30, ge=1, le=3600)
    detect_timezone: str = Field('Asia/Seoul', min_length=1, max_length=64)
    # 이보다 오래된 구간은 재지 않는다. 쌓아 둔 로그를 처음부터 다시 잴 때만 늘린다(9절).
    detect_lookback_hours: int = Field(48, ge=1, le=24 * 90)

    # 평소 행동 (3절): 학습할 기준 기간과, 모델을 만들 만큼 기록이 있는지 보는 조건
    detect_baseline_days: int = Field(14, ge=1, le=90)
    detect_min_active_windows: int = Field(30, ge=1)
    detect_min_active_days: int = Field(3, ge=1)

    # 학습 모델 (4절)
    model_trees: int = Field(200, ge=10, le=1000)         # Isolation Forest 트리 수
    model_samples: int = Field(256, ge=16, le=4096)       # 트리 하나가 학습할 평소 구간 수 (기록이 적으면 전부)
    model_quantile: float = Field(0.99, ge=0.5, le=1.0)   # 평소 구간 고립 점수 중 이 분위수를 고립 기준으로
    model_outside_limit: float = Field(3.0, gt=0, le=100)  # 범위 밖 점수가 이 값을 넘으면 알림

    # 평소 기록이 모자라 모델이 없을 때의 고정 기준 (4절, 10분 구간당)
    detect_call_fixed: int = Field(60, ge=1)
    detect_failure_fixed: int = Field(10, ge=1)

    @model_validator(mode='after')
    def reachable(self):
        if self.detect_min_active_days > self.detect_baseline_days:
            raise ValueError('DETECT_MIN_ACTIVE_DAYS cannot exceed DETECT_BASELINE_DAYS')
        return self
