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
    detect_baseline_days: int = Field(14, ge=1, le=90)
    detect_min_active_windows: int = Field(30, ge=1)
    detect_min_active_days: int = Field(3, ge=1)
    detect_sigma: float = Field(3.0, gt=0, le=10)
    detect_call_floor: int = Field(20, ge=1)
    detect_call_fixed: int = Field(60, ge=1)
    detect_failure_floor: int = Field(5, ge=1)
    detect_failure_fixed: int = Field(10, ge=1)
    detect_hour_min_calls: int = Field(3, ge=1)

    # AI 판단. 켜면 위 기준값 탐지 대신 AI가 평소 행동과 비교해 알림을 만든다.
    ai_enabled: bool = False
    ai_model: str = Field('claude-opus-5-5', min_length=1, max_length=64)
    ai_min_calls: int = Field(5, ge=1)
    ai_daily_limit: int = Field(200, ge=1)

    @model_validator(mode='after')
    def reachable(self):
        if self.detect_min_active_days > self.detect_baseline_days:
            raise ValueError('DETECT_MIN_ACTIVE_DAYS cannot exceed DETECT_BASELINE_DAYS')
        return self
