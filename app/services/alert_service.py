"""알림 조회·판정. 알림은 탐지기만 만들고, API는 status만 바꾼다."""
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import AnomalyAlert
from app.detector.rules import COUNTED_SQL
from app.schemas.alert import AlertDetail, AlertEvent, AlertRead

EVENT_LIMIT = 100

EVENTS_SQL = """
SELECT l.log_id, l.timestamp, l.session_id, l.sequence_no, l.tool_name, l.status, l.error_code, l.duration_ms
FROM behavior_logs l
WHERE l.user_id = :user_id AND l.agent_id = :agent_id
  AND l.timestamp >= :start AND l.timestamp < :end AND {counted}
ORDER BY l.timestamp, l.sequence_no, l.log_id
LIMIT :limit
"""


def list_alerts(db: Session, *, status: str | None, rule_id: str | None, user_id: str | None,
                agent_id: str | None, limit: int, offset: int) -> tuple[list[AlertRead], int]:
    conditions = [column == value for column, value in (
        (AnomalyAlert.status, status), (AnomalyAlert.rule_id, rule_id),
        (AnomalyAlert.user_id, user_id), (AnomalyAlert.agent_id, agent_id)) if value is not None]
    total = db.scalar(select(func.count()).select_from(AnomalyAlert).where(*conditions))
    rows = db.scalars(select(AnomalyAlert).where(*conditions)
                      .order_by(AnomalyAlert.window_start.desc(), AnomalyAlert.alert_id)
                      .limit(limit).offset(offset)).all()
    return [AlertRead.model_validate(row) for row in rows], total


def get_alert(db: Session, alert_id: UUID) -> AlertDetail | None:
    alert = db.get(AnomalyAlert, alert_id)
    if alert is None:
        return None
    events = db.execute(text(EVENTS_SQL.format(counted=COUNTED_SQL[alert.rule_id])), {
        'user_id': alert.user_id, 'agent_id': alert.agent_id,
        'start': alert.window_start, 'end': alert.window_end, 'limit': EVENT_LIMIT,
    }).all()
    return AlertDetail(**AlertRead.model_validate(alert).model_dump(),
                       events=[AlertEvent.model_validate(row) for row in events])


def review_alert(db: Session, alert_id: UUID, status: str) -> AlertRead | None:
    alert = db.get(AnomalyAlert, alert_id)
    if alert is None:
        return None
    if alert.status != status:
        try:
            # 탐지기가 같은 행의 건수를 갱신할 수 있으므로 판정 컬럼만 바꾼다.
            alert.status = status
            alert.reviewed_at = None if status == 'open' else func.now()
            db.commit()
            db.refresh(alert)
        except Exception:
            db.rollback()
            raise
    return AlertRead.model_validate(alert)
