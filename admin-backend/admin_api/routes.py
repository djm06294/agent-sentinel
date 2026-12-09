"""관리 API (B-02 ~ B-06).

TODO(T-03 관리자 인증): B-01 로그인 이후 모든 관리 API에 관리자 토큰을 요구하고,
policy/check는 MCP 전용 토큰으로 보호한다. 지금은 127.0.0.1에만 노출해 로컬 개발용으로 쓴다.
"""
import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api import crud, policy_engine, tokens
from admin_api.db import get_db
from admin_api.errors import ApiError
from admin_api.models import AccessPolicy, Agent, AgentUser, TargetServer
from admin_api.schemas import (DEPARTMENTS, POLICY_TARGET_FIELDS, AgentCreate, AgentRead, AgentUpdate, AgentUserCreate,
                               AgentUserRead, AgentUserUpdate, PolicyCheckRequest, PolicyCheckResponse,
                               PolicyCreate, PolicyRead, PolicyUpdate, ServerCreate, ServerRead, ServerUpdate,
                               TokenIssued)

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


@router.post('/agent-users/{user_id}/token', response_model=TokenIssued, status_code=201, tags=['agent-users'])
def issue_token(user_id: str, db: Session = DB):
    """토큰을 새로 발급한다. 기존 토큰은 즉시 무효가 된다. 원문은 이 응답에서 한 번만 보인다."""
    user = crud.get_or_404(db, AgentUser, user_id)
    if not user.is_active:
        raise ApiError(409, 'inactive_user', f'Inactive user cannot receive a token: {user_id}')
    token = tokens.generate_token()
    user.token_hash = tokens.hash_token(token)
    crud.save(db, user)
    return TokenIssued(user_id=user_id, token=token)


@router.delete('/agent-users/{user_id}/token', status_code=204, tags=['agent-users'])
def revoke_token(user_id: str, db: Session = DB):
    user = crud.get_or_404(db, AgentUser, user_id)
    user.token_hash = None
    crud.save(db, user)
    return Response(status_code=204)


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


# ── 접근 정책 (B-05) ──────────────────────────────────────
@router.get('/policies', response_model=list[PolicyRead], tags=['policies'])
def list_policies(db: Session = DB):
    return db.scalars(select(AccessPolicy).order_by(AccessPolicy.priority, AccessPolicy.created_at)).all()


@router.post('/policies', response_model=PolicyRead, status_code=201, tags=['policies'])
def create_policy(body: PolicyCreate, db: Session = DB):
    data = body.model_dump()
    data.update(crud.policy_targets(db, data))
    return crud.create(db, AccessPolicy(**data))


@router.get('/policies/{policy_id}', response_model=PolicyRead, tags=['policies'])
def get_policy(policy_id: uuid.UUID, db: Session = DB):
    return crud.get_or_404(db, AccessPolicy, policy_id)


@router.patch('/policies/{policy_id}', response_model=PolicyRead, tags=['policies'])
def update_policy(policy_id: uuid.UUID, body: PolicyUpdate, db: Session = DB):
    policy = crud.get_or_404(db, AccessPolicy, policy_id)
    changes = body.changes()
    if set(POLICY_TARGET_FIELDS) & changes.keys():
        merged = {f: changes.get(f, getattr(policy, f)) for f in POLICY_TARGET_FIELDS}
        changes.update(crud.policy_targets(db, merged))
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
