"""이상탐지기 설정 (docs/ANOMALY_DETECTION.md 10절).

환경변수 이름이 곧 필드 이름이다. 비어 있는 값은 기본값을 쓴다(Compose가 미설정 변수를 빈 값으로 넘긴다).
잘못된 값이면 생성할 때 ValidationError가 나고, 탐지기는 시작하지 않는다.
"""
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DetectorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', env_ignore_empty=True)

    # model: 평소 행동을 학습한 모델(12절), rules: 기준값(4절). 둘 중 하나만 돈다.
    detect_method: Literal['model', 'rules'] = 'model'
    detector_interval_seconds: int = Field(30, ge=1, le=3600)
    detect_timezone: str = Field('Asia/Seoul', min_length=1, max_length=64)
    detect_baseline_days: int = Field(14, ge=1, le=90)
    detect_min_active_windows: int = Field(30, ge=1)
    detect_min_active_days: int = Field(3, ge=1)
    detect_sigma: float = Field(3.0, gt=0, le=10)
    detect_call_floor: int = Field(20, ge=1)
    detect_call_fixed: int = Field(60, ge=1)
    detect_failure_floor: int = Field(5, ge=1)
    detect_failure_fixed: int = Field(10, ge=1)
    detect_hour_min_calls: int = Field(3, ge=1)

    # 학습 모델 (12절). 평소 기록 기준은 위 detect_baseline_days·detect_min_active_*를 같이 쓴다.
    model_neighbors: int = Field(5, ge=1, le=50)      # 벗어남 점수를 잴 가장 가까운 평소 구간 수
    model_quantile: float = Field(0.99, ge=0.5, le=1.0)  # 평소 구간 점수 중 이 분위수를 알림 기준으로
    model_min_score: float = Field(3.0, gt=0, le=100)  # 알림 기준의 최소값

    @model_validator(mode='after')
    def reachable(self):
        if self.detect_min_active_days > self.detect_baseline_days:
            raise ValueError('DETECT_MIN_ACTIVE_DAYS cannot exceed DETECT_BASELINE_DAYS')
        return self
