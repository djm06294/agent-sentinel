"""알림 API 입출력 (docs/ANOMALY_DETECTION.md 7절)."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

# 새 알림은 BEHAVIOR_ANOMALY뿐이다. 앞의 셋은 학습 모델로 합치기 전에 만들어진 알림을 조회하려고 남긴다.
RuleId = Literal['CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR', 'BEHAVIOR_ANOMALY']
AlertStatus = Literal['open', 'normal', 'suspicious']


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    alert_id: UUID
    rule_id: RuleId
    user_id: str
    agent_id: str
    window_start: datetime
    window_end: datetime
    event_count: int
    threshold: int
    baseline: dict
    first_event_at: datetime
    last_event_at: datetime
    status: AlertStatus
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AlertEvent(BaseModel):
    """근거 로그. 원문이 없는 행동 로그 필드 중 판정에 필요한 것만 보여준다."""
    model_config = ConfigDict(from_attributes=True)
    log_id: UUID
    timestamp: datetime
    session_id: str
    sequence_no: int
    tool_name: str
    status: str
    error_code: str | None
    duration_ms: int


class AlertDetail(AlertRead):
    events: list[AlertEvent]


class ListMeta(BaseModel):
    total: int
    limit: int
    offset: int


class AlertListResponse(BaseModel):
    data: list[AlertRead]
    meta: ListMeta


class AlertResponse(BaseModel):
    data: AlertRead


class AlertDetailResponse(BaseModel):
    data: AlertDetail


class AlertReview(BaseModel):
    """관리자 판정. normal은 기준선에 넣고, open·suspicious는 기준선에서 뺀다."""
    model_config = ConfigDict(extra='forbid')
    status: AlertStatus
