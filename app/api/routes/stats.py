"""대시보드 통계 API (docs/API_SPEC.md "대시보드 통계").

TODO(T-03): 다른 API와 함께 인증을 붙인다.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.log import ErrorResponse
from app.schemas.stats import StatsResponse
from app.services.stats_service import get_stats

router = APIRouter(prefix='/api/v1/stats', tags=['stats'], responses={
    422: {'model': ErrorResponse}, 503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})


@router.get('', response_model=StatsResponse)
def read_stats(days: Annotated[int, Query(ge=1, le=90)] = 14, db: Session = Depends(get_db)):
    return {'data': get_stats(db, days)}
