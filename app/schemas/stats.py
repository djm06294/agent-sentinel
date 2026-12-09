"""대시보드 통계 API 출력 (docs/API_SPEC.md "대시보드 통계")."""
from datetime import date

from pydantic import BaseModel, computed_field


class DailyCount(BaseModel):
    """하루(한국 시각) 동안의 결과별 호출 수"""
    date: date
    success: int = 0
    failure: int = 0
    denied: int = 0

    @computed_field
    @property
    def total(self) -> int:
        return self.success + self.failure + self.denied


class SubjectCount(BaseModel):
    """기간 동안 호출이 많은 사용자 또는 에이전트"""
    id: str
    total: int
    failure: int
    denied: int


class Stats(BaseModel):
    timezone: str
    days: int
    today: DailyCount
    daily: list[DailyCount]
    top_users: list[SubjectCount]
    top_agents: list[SubjectCount]
    open_alerts: int
    alerts_today: int


class StatsResponse(BaseModel):
    data: Stats
