from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (BigInteger, CheckConstraint, DateTime, Float, Index, Integer, String, UniqueConstraint,
                        func)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class BehaviorLog(Base):
    __tablename__ = 'behavior_logs'
    __table_args__ = (
        UniqueConstraint('agent_id', 'session_id', 'sequence_no', name='uq_log_sequence'),
        CheckConstraint('sequence_no >= 0', name='ck_sequence'),
        CheckConstraint('duration_ms >= 0', name='ck_duration'),
        CheckConstraint("status IN ('success', 'failure', 'denied')", name='ck_status'),
        CheckConstraint("(status = 'success' AND error_code IS NULL) OR (status <> 'success' AND error_code IS NOT NULL)", name='ck_error'),
        CheckConstraint("jsonb_typeof(metadata) = 'object' AND octet_length(metadata::text) <= 1024", name='ck_metadata'),
        Index('ix_logs_agent_time', 'agent_id', 'timestamp'),
        Index('ix_logs_session_time', 'session_id', 'timestamp'),
        Index('ix_logs_time', 'timestamp', 'log_id'),
        Index('ix_logs_request', 'request_id'),
        # 이상탐지기가 새로 저장된 로그를 고를 때 쓴다 (docs/ANOMALY_DETECTION.md 6절).
        Index('ix_logs_received', 'received_at'),
    )
    log_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    sequence_no: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict] = mapped_column('metadata', JSONB, nullable=False, default=dict)


ALERT_RULES = ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR', 'BEHAVIOR_ANOMALY')
ALERT_STATUSES = ('open', 'normal', 'suspicious')


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AnomalyAlert(Base):
    """2계층 이상탐지 결과. 탐지기만 만들고, 관리자는 status만 바꾼다."""
    __tablename__ = 'anomaly_alerts'
    __table_args__ = (
        # 같은 항목·주체·구간에는 알림 1건. 탐지기 UPSERT의 기준이다.
        UniqueConstraint('rule_id', 'user_id', 'agent_id', 'window_start', name='uq_alert_window'),
        CheckConstraint(_in('rule_id', ALERT_RULES), name='ck_alert_rule'),
        CheckConstraint(_in('status', ALERT_STATUSES), name='ck_alert_status'),
        CheckConstraint('threshold >= 1 AND event_count >= threshold', name='ck_alert_count'),
        # 센 로그가 구간 안에 있어야 한다. window_end > window_start도 여기서 따라 나온다.
        CheckConstraint('window_start <= first_event_at AND first_event_at <= last_event_at '
                        'AND last_event_at < window_end', name='ck_alert_events'),
        CheckConstraint("(status <> 'open') = (reviewed_at IS NOT NULL)", name='ck_alert_review'),
        CheckConstraint("jsonb_typeof(baseline) = 'object'", name='ck_alert_baseline'),
        Index('ix_alerts_time', 'window_start', 'alert_id'),
        Index('ix_alerts_status_time', 'status', 'window_start'),
        # 기준선에서 뺄 구간(open·suspicious)을 주체별로 찾는다.
        Index('ix_alerts_subject_status', 'user_id', 'agent_id', 'status'),
    )
    alert_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    threshold: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline: Mapped[dict] = mapped_column(JSONB, nullable=False)
    first_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='open', server_default='open')
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


SCORE_RESULTS = ('normal', 'anomalous', 'no_model')


class WindowScore(Base):
    """학습 모델이 잰 10분 구간 (docs/ANOMALY_DETECTION.md 12절). 같은 구간을 다시 재지 않게 정상도 남긴다.
    호출 수가 바뀌면(늦게 온 로그) 다시 재고 이 행을 고친다. no_model은 평소 기록이 모자라 재지 못한 구간이다."""
    __tablename__ = 'window_scores'
    __table_args__ = (
        UniqueConstraint('user_id', 'agent_id', 'window_start', name='uq_score_window'),
        CheckConstraint(_in('result', SCORE_RESULTS), name='ck_score_result'),
        CheckConstraint("(result = 'no_model') = (score IS NULL) AND (score IS NULL) = (threshold IS NULL)",
                        name='ck_score_value'),
        CheckConstraint('call_count >= 1', name='ck_score_calls'),
    )
    score_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    call_count: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class DetectorState(Base):
    """탐지기 체크포인트. 행은 name='default' 하나뿐이다."""
    __tablename__ = 'detector_state'
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)
