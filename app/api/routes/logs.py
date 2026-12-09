from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.log import ErrorResponse, LogCreate, LogListResponse, LogResponse
from app.services.log_service import create_log, list_logs, read_log

router = APIRouter(prefix='/api/v1/logs', tags=['logs'], responses={
    422: {'model': ErrorResponse}, 503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})

IdentifierQuery = Annotated[str | None, Query(min_length=1, max_length=128,
                                              pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]*$')]


@router.post('', response_model=LogResponse, status_code=201,
             responses={409: {'model': ErrorResponse}, 413: {'model': ErrorResponse}})
def insert_log(payload: LogCreate, db: Session = Depends(get_db)):
    return {'data': create_log(db, payload)}


# TODO(T-03): 알림 API와 함께 인증을 붙인다. 지금은 127.0.0.1(또는 웹 서버 뒤)에만 노출한다.
@router.get('', response_model=LogListResponse)
def read_logs(user_id: IdentifierQuery = None, agent_id: IdentifierQuery = None,
              session_id: IdentifierQuery = None, tool_name: IdentifierQuery = None,
              status: Literal['success', 'failure', 'denied'] | None = None,
              start: Annotated[AwareDatetime | None, Query(alias='from')] = None,
              end: Annotated[AwareDatetime | None, Query(alias='to')] = None,
              limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
              db: Session = Depends(get_db)):
    data, total = list_logs(db, user_id=user_id, agent_id=agent_id, session_id=session_id,
                            tool_name=tool_name, status=status, start=start, end=end,
                            limit=limit, offset=offset)
    return {'data': data, 'meta': {'total': total, 'limit': limit, 'offset': offset}}


@router.get('/{log_id}', response_model=LogResponse, responses={404: {'model': ErrorResponse}})
def get_log(log_id: UUID, db: Session = Depends(get_db)):
    result = read_log(db, log_id)
    if result is None:
        raise HTTPException(status_code=404, detail='Log not found')
    return {'data': result}
