from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import BehaviorLog
from app.schemas.log import LogCreate, LogRead


def serialize(row: BehaviorLog) -> LogRead:
    values = {name: getattr(row, name) for name in LogRead.model_fields if name != 'metadata'}
    return LogRead(**values, metadata=row.metadata_json)


def create_log(db: Session, payload: LogCreate) -> LogRead:
    values = payload.model_dump(exclude={'metadata'})
    row = BehaviorLog(**values, metadata_json=payload.metadata.model_dump(exclude_none=True))
    try:
        db.add(row)
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        raise
    return serialize(row)


def read_log(db: Session, log_id: UUID) -> LogRead | None:
    row = db.get(BehaviorLog, log_id)
    return serialize(row) if row is not None else None


def list_logs(db: Session, *, user_id: str | None, agent_id: str | None, session_id: str | None,
              tool_name: str | None, status: str | None, start: datetime | None, end: datetime | None,
              limit: int, offset: int) -> tuple[list[LogRead], int]:
    """최신 로그부터. start 이상 end 미만 (둘 다 선택)."""
    conditions = [column == value for column, value in (
        (BehaviorLog.user_id, user_id), (BehaviorLog.agent_id, agent_id),
        (BehaviorLog.session_id, session_id), (BehaviorLog.tool_name, tool_name),
        (BehaviorLog.status, status)) if value is not None]
    if start is not None:
        conditions.append(BehaviorLog.timestamp >= start)
    if end is not None:
        conditions.append(BehaviorLog.timestamp < end)
    total = db.scalar(select(func.count()).select_from(BehaviorLog).where(*conditions))
    rows = db.scalars(select(BehaviorLog).where(*conditions)
                      .order_by(BehaviorLog.timestamp.desc(), BehaviorLog.log_id.desc())
                      .limit(limit).offset(offset)).all()
    return [serialize(row) for row in rows], total
