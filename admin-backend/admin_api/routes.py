"""관리 API (B-02 ~ B-06).

TODO(T-03 관리자 인증): B-01 로그인 이후 모든 관리 API에 관리자 토큰을 요구하고,
policy/check는 MCP 전용 토큰으로 보호한다. 지금은 127.0.0.1에만 노출해 로컬 개발용으로 쓴다.
"""
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from admin_api import crud, policy_engine, tokens
from admin_api.config import get_settings
from admin_api.db import get_db
from admin_api.errors import ApiError
from admin_api.models import AccessPolicy, Agent, AgentUser, EnrollmentCode, TargetServer
from admin_api.objects import business_database_name, list_tables
from admin_api.schemas import (POLICY_TARGET_FIELDS, AgentCreate, AgentRead, AgentUpdate, AgentUserCreate,
                               AgentUserRead, AgentUserUpdate, EnrollmentIssued, PolicyCheckRequest,
                               PolicyCheckResponse, PolicyCreate, PolicyRead, PolicyUpdate, ServerCreate,
                               ServerRead, ServerUpdate, TokenExpiryUpdate, TokenIssued, TokenIssueRequest,
                               TokenStatus)

router = APIRouter(prefix='/api')
DB = Depends(get_db)


# ── 사용자 (B-02) ─────────────────────────────────────────
@router.get('/agent-users', response_model=list[AgentUserRead], tags=['agent-users'])
def list_users(db: Session = DB):
    return db.scalars(select(AgentUser).order_by(AgentUser.id)).all()


@router.post('/agent-users', response_model=AgentUserRead, status_code=201, tags=['agent-users'])
def create_user(body: AgentUserCreate, db: Session = DB):
    crud.require_all(db, Agent, body.agent_ids, 'agent_ids')
    return crud.create(db, AgentUser(**body.model_dump()))


@router.get('/agent-users/{user_id}', response_model=AgentUserRead, tags=['agent-users'])
def get_user(user_id: str, db: Session = DB):
    return crud.get_or_404(db, AgentUser, user_id)


@router.patch('/agent-users/{user_id}', response_model=AgentUserRead, tags=['agent-users'])
def update_user(user_id: str, body: AgentUserUpdate, db: Session = DB):
    user = crud.get_or_404(db, AgentUser, user_id)
    changes = body.changes()
    if 'agent_ids' in changes:
        crud.require_all(db, Agent, changes['agent_ids'], 'agent_ids')
    return crud.update(db, user, changes)


@router.delete('/agent-users/{user_id}', status_code=204, tags=['agent-users'])
def delete_user(user_id: str, db: Session = DB):
    """사용자를 지우고, 그 사용자를 직접 고른 정책의 대상 목록에서도 뺀다 (토큰도 함께 사라진다)."""
    user = crud.get_or_404(db, AgentUser, user_id)
    for policy in db.scalars(select(AccessPolicy)):
        if user_id in policy.user_ids:
            policy.user_ids = [u for u in policy.user_ids if u != user_id]
    db.delete(user)
    db.commit()
    return Response(status_code=204)


def _token_status(user: AgentUser) -> TokenStatus:
    if user.token_hash is None:
        return TokenStatus(user_id=user.id, has_token=False, status='none', expires_at=None)
    expired = tokens.is_expired(user.token_expires_at, tokens.utc_now())
    return TokenStatus(user_id=user.id, has_token=True, status='expired' if expired else 'active',
                       expires_at=user.token_expires_at)


@router.get('/agent-users/{user_id}/token', response_model=TokenStatus, tags=['agent-users'])
def get_token_status(user_id: str, db: Session = DB):
    return _token_status(crud.get_or_404(db, AgentUser, user_id))


@router.post('/agent-users/{user_id}/token', response_model=TokenIssued, status_code=201, tags=['agent-users'])
def issue_token(user_id: str, body: TokenIssueRequest | None = None, db: Session = DB):
    """토큰을 새로 발급한다 (기간은 expires_in_days, 기본 90일). 기존 토큰은 즉시 무효가 된다.
    원문은 이 응답에서 한 번만 보인다. 사용자에게는 등록 문자열(/enrollment)을 주는 것을 권장한다."""
    user = crud.get_or_404(db, AgentUser, user_id)
    if not user.is_active:
        raise ApiError(409, 'inactive_user', f'Inactive user cannot receive a token: {user_id}')
    if not user.is_approved:
        raise ApiError(409, 'unapproved_user', f'Approve the user before issuing a token: {user_id}')
    days = (body or TokenIssueRequest()).expires_in_days
    token = tokens.generate_token()
    user.token_hash = tokens.hash_token(token)
    user.token_expires_at = tokens.utc_now() + timedelta(days=days)
    crud.save(db, user)
    return TokenIssued(user_id=user_id, token=token, expires_at=user.token_expires_at)


@router.patch('/agent-users/{user_id}/token', response_model=TokenStatus, tags=['agent-users'])
def update_token_expiry(user_id: str, body: TokenExpiryUpdate, db: Session = DB):
    """토큰 값은 그대로 두고 만료 시각만 바꾼다. 지금 이후, 지금부터 최대 365일 안이어야 한다.
    바로 무효로 하려면 DELETE로 폐기한다."""
    user = crud.get_or_404(db, AgentUser, user_id)
    if user.token_hash is None:
        raise ApiError(409, 'no_token', f'User has no token to update: {user_id}')
    now = tokens.utc_now()
    expires_at = tokens.as_utc(body.expires_at)
    if expires_at <= now:
        raise ApiError(422, 'invalid_expiry', 'expires_at must be in the future (use DELETE to revoke)')
    if expires_at > now + timedelta(days=tokens.TOKEN_DAYS_MAX):
        raise ApiError(422, 'invalid_expiry', f'expires_at can be at most {tokens.TOKEN_DAYS_MAX} days ahead')
    user.token_expires_at = expires_at
    crud.save(db, user)
    return _token_status(user)


@router.delete('/agent-users/{user_id}/token', status_code=204, tags=['agent-users'])
def revoke_token(user_id: str, db: Session = DB):
    user = crud.get_or_404(db, AgentUser, user_id)
    user.token_hash = None
    user.token_expires_at = None
    crud.save(db, user)
    return Response(status_code=204)


@router.post('/agent-users/{user_id}/enrollment', response_model=EnrollmentIssued, status_code=201,
             tags=['agent-users'])
def issue_enrollment(user_id: str, body: TokenIssueRequest | None = None, db: Session = DB):
    """등록 문자열을 만든다. 사용자는 이 값을 에이전트에게 한 번만 전한다.
    10분 안에 에이전트가 게이트에 보내야 하고, 한 번 쓰면 끝난다. 쓰면 토큰이 발급되고 기존 토큰은 무효가 된다.
    이전에 만든 미사용 등록 문자열은 모두 무효가 된다."""
    gate_url = get_settings().gate_public_url.rstrip('/')
    if not gate_url:
        raise ApiError(503, 'gate_url_not_configured', 'ADMIN_GATE_PUBLIC_URL is not set')
    user = crud.get_or_404(db, AgentUser, user_id)
    if not user.is_active:
        raise ApiError(409, 'inactive_user', f'Inactive user cannot enroll: {user_id}')
    if not user.is_approved:
        raise ApiError(409, 'unapproved_user', f'Approve the user before enrollment: {user_id}')
    days = (body or TokenIssueRequest()).expires_in_days
    now = tokens.utc_now()
    for old in db.scalars(select(EnrollmentCode).where(EnrollmentCode.user_id == user_id,
                                                       EnrollmentCode.used_at.is_(None))):
        old.used_at = now
    code = tokens.generate_enroll_code()
    row = EnrollmentCode(user_id=user_id, code_hash=tokens.hash_token(code), token_days=days,
                         expires_at=now + tokens.ENROLL_CODE_TTL)
    db.add(row)
    crud.save(db, row)
    return EnrollmentIssued(user_id=user_id, enrollment=tokens.encode_enrollment(gate_url, code),
                            code_expires_at=row.expires_at, token_expires_in_days=days)


@router.get('/departments', response_model=list[str], tags=['agent-users'])
def list_departments(db: Session = DB):
    """정책에서 고를 수 있는 부서 = 정해진 부서 목록 + (목록 도입 전에 입력된) 사용자 부서 값."""
    return crud.known_departments(db)


# ── 에이전트 종류 (B-03) ──────────────────────────────────
@router.get('/agents', response_model=list[AgentRead], tags=['agents'])
def list_agents(db: Session = DB):
    return db.scalars(select(Agent).order_by(Agent.id)).all()


@router.post('/agents', response_model=AgentRead, status_code=201, tags=['agents'])
def create_agent(body: AgentCreate, db: Session = DB):
    return crud.create(db, Agent(**body.model_dump()))


@router.get('/agents/{agent_id}', response_model=AgentRead, tags=['agents'])
def get_agent(agent_id: str, db: Session = DB):
    return crud.get_or_404(db, Agent, agent_id)


@router.patch('/agents/{agent_id}', response_model=AgentRead, tags=['agents'])
def update_agent(agent_id: str, body: AgentUpdate, db: Session = DB):
    return crud.update(db, crud.get_or_404(db, Agent, agent_id), body.changes())


# ── 대상 서버 (B-04) ──────────────────────────────────────
@router.get('/servers', response_model=list[ServerRead], tags=['servers'])
def list_servers(db: Session = DB):
    return db.scalars(select(TargetServer).order_by(TargetServer.id)).all()


@router.post('/servers', response_model=ServerRead, status_code=201, tags=['servers'])
def create_server(body: ServerCreate, db: Session = DB):
    return crud.create(db, TargetServer(**body.model_dump()))


@router.get('/servers/{server_id}', response_model=ServerRead, tags=['servers'])
def get_server(server_id: str, db: Session = DB):
    return crud.get_or_404(db, TargetServer, server_id)


@router.patch('/servers/{server_id}', response_model=ServerRead, tags=['servers'])
def update_server(server_id: str, body: ServerUpdate, db: Session = DB):
    return crud.update(db, crud.get_or_404(db, TargetServer, server_id), body.changes())


@router.delete('/servers/{server_id}', status_code=204, tags=['servers'])
def delete_server(server_id: str, db: Session = DB):
    """대상 서버를 지우고, 정책의 대상 서버 목록에서도 뺀다 (사용자 삭제와 같은 방식).
    지운 뒤 이 DB로 오는 요청은 UNKNOWN_SERVER로 막힌다."""
    server = crud.get_or_404(db, TargetServer, server_id)
    for policy in db.scalars(select(AccessPolicy)):
        if server_id in policy.server_ids:
            policy.server_ids = [s for s in policy.server_ids if s != server_id]
    db.delete(server)
    db.commit()
    return Response(status_code=204)


@router.get('/servers/{server_id}/objects', tags=['servers'])
def list_server_objects(server_id: str, db: Session = DB):
    """대상 DB의 테이블 목록 (정책 화면용, 명세 E-1). 읽기 전용 계정으로 읽는다.

    업무 DB 설정이 없거나, 이 서버의 DB 이름과 다르거나, 연결에 실패하면 503이고 이유를 메시지에 담는다.
    화면은 이 메시지를 보여 주고, 목록 대신 직접 입력 방식으로 바뀐다.
    """
    server = crud.get_or_404(db, TargetServer, server_id)
    url = get_settings().business_db_url
    if url is None:
        raise ApiError(503, 'objects_unavailable',
                       '업무 DB 연결 설정이 없어 테이블 목록을 가져올 수 없습니다. 관리자에게 문의하세요.')
    business_db = business_database_name(url.get_secret_value())
    if business_db != server.database:
        raise ApiError(503, 'objects_unavailable',
                       f"데이터베이스 이름이 다릅니다. 이 대상 서버는 '{server.database}', 업무 DB는 '{business_db}'입니다. "
                       f"대상 서버의 데이터베이스 이름을 '{business_db}'로 고치세요.")
    try:
        return list_tables(url.get_secret_value())
    except SQLAlchemyError:
        raise ApiError(503, 'objects_unavailable', '업무 DB에 연결하지 못해 테이블 목록을 가져올 수 없습니다.')


@router.get('/business-databases', response_model=list[str], tags=['servers'])
def list_business_databases():
    """대상 서버의 데이터베이스 이름으로 고를 수 있는 업무 DB 이름. 업무 DB 연결 설정(ADMIN_BUSINESS_DB_URL)에서 읽는다.
    업무 DB는 연결 하나뿐이라 보통 한 개이고, 설정이 없으면 빈 목록이다."""
    url = get_settings().business_db_url
    if url is None:
        return []
    name = business_database_name(url.get_secret_value())
    return [name] if name else []


# ── 접근 정책 (B-05) ──────────────────────────────────────
@router.get('/policies', response_model=list[PolicyRead], tags=['policies'])
def list_policies(db: Session = DB):
    return db.scalars(select(AccessPolicy).order_by(AccessPolicy.priority, AccessPolicy.created_at)).all()


@router.post('/policies', response_model=PolicyRead, status_code=201, tags=['policies'])
def create_policy(body: PolicyCreate, db: Session = DB,
                  x_admin_user: str | None = Header(default=None, max_length=128)):
    # 작성자는 Caddy가 넘기는 X-Admin-User 헤더 값이다 (관리자 로그인 T-03 전에는 비어 있을 수 있다)
    data = body.model_dump()
    data.update(crud.policy_targets(db, data))
    data['created_by'] = data['updated_by'] = x_admin_user
    return crud.create(db, AccessPolicy(**data))


@router.get('/policies/{policy_id}', response_model=PolicyRead, tags=['policies'])
def get_policy(policy_id: uuid.UUID, db: Session = DB):
    return crud.get_or_404(db, AccessPolicy, policy_id)


@router.patch('/policies/{policy_id}', response_model=PolicyRead, tags=['policies'])
def update_policy(policy_id: uuid.UUID, body: PolicyUpdate, db: Session = DB,
                  x_admin_user: str | None = Header(default=None, max_length=128)):
    policy = crud.get_or_404(db, AccessPolicy, policy_id)
    changes = body.changes()
    if set(POLICY_TARGET_FIELDS) & changes.keys():
        merged = {f: changes.get(f, getattr(policy, f)) for f in POLICY_TARGET_FIELDS}
        changes.update(crud.policy_targets(db, merged))
    changes['updated_by'] = x_admin_user
    return crud.update(db, policy, changes)


@router.delete('/policies/{policy_id}', status_code=204, tags=['policies'])
def delete_policy(policy_id: uuid.UUID, db: Session = DB):
    db.delete(crud.get_or_404(db, AccessPolicy, policy_id))
    db.commit()
    return Response(status_code=204)


# ── 정책 확인 (B-06) — MCP Gateway가 SQL 실행 전에 호출 ──
@router.post('/policy/check', response_model=PolicyCheckResponse, tags=['policy-check'])
def check_policy(body: PolicyCheckRequest, db: Session = DB):
    return policy_engine.check(db, body)
