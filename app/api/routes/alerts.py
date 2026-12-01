"""알림 API (docs/ANOMALY_DETECTION.md 7절). 만들기·지우기는 없다. 알림은 탐지기만 만든다.

TODO(T-03): 다른 API와 함께 인증을 붙이고, 판정한 관리자(reviewed_by)를 남긴다.
"""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.alert import (AlertDetailResponse, AlertListResponse, AlertResponse, AlertReview, AlertStatus,
                               RuleId)
from app.schemas.log import ErrorResponse
from app.services.alert_service import get_alert, list_alerts, review_alert

router = APIRouter(prefix='/api/v1/alerts', tags=['alerts'], responses={
    422: {'model': ErrorResponse}, 503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})

IdentifierQuery = Annotated[str | None, Query(min_length=1, max_length=128,
                                              pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]*$')]


@router.get('', response_model=AlertListResponse)
def read_alerts(status: AlertStatus | None = None, rule_id: RuleId | None = None,
                user_id: IdentifierQuery = None, agent_id: IdentifierQuery = None,
                limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
                db: Session = Depends(get_db)):
    data, total = list_alerts(db, status=status, rule_id=rule_id, user_id=user_id, agent_id=agent_id,
                              limit=limit, offset=offset)
    return {'data': data, 'meta': {'total': total, 'limit': limit, 'offset': offset}}


@router.get('/{alert_id}', response_model=AlertDetailResponse, responses={404: {'model': ErrorResponse}})
def read_alert(alert_id: UUID, db: Session = Depends(get_db)):
    result = get_alert(db, alert_id)
    if result is None:
        raise HTTPException(status_code=404, detail='Alert not found')
    return {'data': result}


@router.patch('/{alert_id}', response_model=AlertResponse, responses={404: {'model': ErrorResponse}})
def update_alert(alert_id: UUID, body: AlertReview, db: Session = Depends(get_db)):
    result = review_alert(db, alert_id, body.status)
    if result is None:
        raise HTTPException(status_code=404, detail='Alert not found')
    return {'data': result}
