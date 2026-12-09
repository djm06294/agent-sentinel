"""라우터에서 공통으로 쓰는 조회·생성·수정 도우미."""
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api.errors import ApiError, not_found
from admin_api.models import Agent, AgentUser, Base, TargetServer
from admin_api.schemas import DEPARTMENTS, POLICY_TARGET_FIELDS

M = TypeVar('M', bound=Base)


def get_or_404(db: Session, model: type[M], key: object) -> M:
    obj = db.get(model, key)
    if obj is None:
        raise not_found(model.__tablename__, key)
    return obj


def require(db: Session, model: type[Base], key: object, field: str) -> None:
    """다른 항목을 가리키는 값이 실제로 있는지 확인 (없으면 422)."""
    if db.get(model, key) is None:
        raise ApiError(422, 'invalid_reference', f'{field} refers to a missing {model.__tablename__}: {key}')


def require_all(db: Session, model: type[Base], keys: list, field: str) -> None:
    """목록의 값이 모두 있는지 확인 (없는 값이 하나라도 있으면 422)."""
    for key in keys:
        require(db, model, key, field)


def known_departments(db: Session) -> list[str]:
    """정해진 부서 목록 뒤에, 목록에 없지만 사용자에 남아 있는 예전 부서 값을 붙인다."""
    used = db.scalars(select(AgentUser.department).where(AgentUser.department.is_not(None))
                      .distinct().order_by(AgentUser.department)).all()
    return [*DEPARTMENTS, *(d for d in used if d not in DEPARTMENTS)]


def policy_targets(db: Session, data: dict) -> dict:
    """정책 대상(사용자·부서, 에이전트, 서버)을 검사하고 정리한 값을 돌려준다.

    "전체"면 목록을 비우고, 아니면 목록이 하나 이상 있어야 하며 모두 실제로 있어야 한다.
    """
    out = {f: data[f] for f in POLICY_TARGET_FIELDS}
    if out['all_users']:
        out['user_ids'], out['departments'] = [], []
    elif not (out['user_ids'] or out['departments']):
        raise ApiError(422, 'validation_error', 'Select users or departments, or all users')
    else:
        require_all(db, AgentUser, out['user_ids'], 'user_ids')
        known = set(known_departments(db))
        for department in out['departments']:
            if department not in known:
                raise ApiError(422, 'invalid_reference', f'departments refers to a missing department: {department}')
    for flag, field, model in (('all_agents', 'agent_ids', Agent), ('all_servers', 'server_ids', TargetServer)):
        if out[flag]:
            out[field] = []
        elif not out[field]:
            raise ApiError(422, 'validation_error', f'Select {field} or set {flag}')
        else:
            require_all(db, model, out[field], field)
    # 같은 값을 두 번 골라도 한 번만 저장
    for field in ('user_ids', 'departments', 'agent_ids', 'server_ids'):
        out[field] = list(dict.fromkeys(out[field]))
    return _check_scope(out)


def _check_scope(out: dict) -> dict:
    """스키마·테이블 범위. 목록 값은 스키마 모델에서 이미 소문자로 바뀌었다."""
    if out['all_schemas']:
        out['schema_names'] = []
    elif not out['schema_names']:
        raise ApiError(422, 'validation_error', 'Select schemas or set all_schemas')
    if out['all_tables']:
        out['table_names'] = []
    elif not out['table_names']:
        raise ApiError(422, 'validation_error', 'Select tables or set all_tables')
    if not out['all_schemas'] and not out['all_tables']:
        schemas = set(out['schema_names'])
        for name in out['table_names']:
            if name.split('.', 1)[0] not in schemas:
                raise ApiError(422, 'invalid_reference', f'table_names refers to a schema not in schema_names: {name}')
    for field in ('schema_names', 'table_names'):
        out[field] = list(dict.fromkeys(out[field]))
    return out


def create(db: Session, obj: M) -> M:
    key = getattr(obj, 'id', None)
    if key is not None and db.get(type(obj), key) is not None:
        raise ApiError(409, 'already_exists', f'{type(obj).__tablename__} already exists: {key}')
    db.add(obj)
    return save(db, obj)


def update(db: Session, obj: M, changes: dict) -> M:
    for name, value in changes.items():
        setattr(obj, name, value)
    return save(db, obj)


def save(db: Session, obj: M) -> M:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(obj)
    return obj
