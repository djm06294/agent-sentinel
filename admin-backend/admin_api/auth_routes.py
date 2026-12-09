"""첫 화면에서 쓰는 API: 관리자 로그인, 사용자 등록·로그인·본인 정보.

Caddy는 이 파일의 경로(/api/admin/login·logout, /api/self/*)만 로그인 없이 열고,
나머지 /api/*는 /api/admin/session으로 관리자 쿠키를 확인한 뒤에 넘긴다 (deploy/Caddyfile).
"""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api import crud, sessions, tokens
from admin_api.config import get_settings
from admin_api.db import get_db
from admin_api.errors import ApiError
from admin_api.models import AccessPolicy, Agent, AgentUser
from admin_api.schemas import AgentUserCreate, Department, Identifier, Input, Name, TokenStatus

router = APIRouter(prefix='/api')
DB = Depends(get_db)
DEV_ADMIN = 'local'


def _set_cookie(request: Request, response: Response, name: str, value: str) -> None:
    secure = request.headers.get('x-forwarded-proto', request.url.scheme) == 'https'
    response.set_cookie(name, value, max_age=get_settings().session_hours * 3600, httponly=True,
                        secure=secure, samesite='strict', path='/')


def _not_authenticated() -> ApiError:
    return ApiError(401, 'not_authenticated', 'Login required')


# ── 관리자 ────────────────────────────────────────────────
class AdminLogin(Input):
    username: str
    password: str


class AdminSession(BaseModel):
    user: str
    # 로그인 설정이 없는 로컬 개발 모드
    dev: bool = False


@router.post('/admin/login', response_model=AdminSession, tags=['auth'])
def admin_login(body: AdminLogin, request: Request, response: Response):
    settings = get_settings()
    if not settings.console_login_enabled:
        return AdminSession(user=DEV_ADMIN, dev=True)
    if not sessions.check_admin_password(body.username, body.password):
        raise ApiError(401, 'invalid_credentials', 'Wrong username or password')
    _set_cookie(request, response, sessions.ADMIN_COOKIE, sessions.sign('admin', body.username))
    return AdminSession(user=body.username)


@router.post('/admin/logout', status_code=204, tags=['auth'])
def admin_logout():
    response = Response(status_code=204)
    response.delete_cookie(sessions.ADMIN_COOKIE, path='/')
    return response


@router.get('/admin/session', response_model=AdminSession, tags=['auth'])
def admin_session(request: Request, response: Response):
    """관리자 쿠키 확인. Caddy forward_auth가 관리 API 앞에서 부르고, X-Admin-User를 정책 작성자로 넘긴다."""
    if not get_settings().console_login_enabled:
        response.headers['X-Admin-User'] = DEV_ADMIN
        return AdminSession(user=DEV_ADMIN, dev=True)
    user = sessions.verify('admin', request.cookies.get(sessions.ADMIN_COOKIE))
    if user is None:
        raise _not_authenticated()
    response.headers['X-Admin-User'] = user
    return AdminSession(user=user)


# ── 사용자 (본인만) ───────────────────────────────────────
class SelfRegister(Input):
    id: Identifier
    name: Name
    department: Department
    agent_ids: list[Identifier]


class SelfLogin(Input):
    id: Identifier
    name: Name
    department: Department


class AgentOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str


class SelfProfile(BaseModel):
    id: str
    name: str
    department: str | None
    agents: list[AgentOption]
    is_active: bool
    is_approved: bool
    # 이 사용자에게 걸린 활성 정책 중 접근을 허용하는 것(NO_ACCESS 제외)이 하나라도 있는지
    has_policy: bool
    token: TokenStatus


def _profile(db: Session, user: AgentUser) -> SelfProfile:
    agents = {a.id: a.name for a in db.scalars(select(Agent))}
    policies = db.scalars(select(AccessPolicy).where(AccessPolicy.is_active)).all()
    has_policy = any(p.permission_level != 'NO_ACCESS' and (
        p.all_users or user.id in p.user_ids or (user.department is not None and user.department in p.departments))
        for p in policies)
    if user.token_hash is None:
        token = TokenStatus(user_id=user.id, has_token=False, status='none', expires_at=None)
    else:
        expired = tokens.is_expired(user.token_expires_at, tokens.utc_now())
        token = TokenStatus(user_id=user.id, has_token=True, status='expired' if expired else 'active',
                            expires_at=user.token_expires_at)
    return SelfProfile(id=user.id, name=user.name, department=user.department,
                       agents=[AgentOption(id=a, name=agents.get(a, a)) for a in user.agent_ids],
                       is_active=user.is_active, is_approved=user.is_approved, has_policy=has_policy, token=token)


@router.get('/self/agents', response_model=list[AgentOption], tags=['self'])
def self_agents(db: Session = DB):
    """등록 화면의 '사용할 에이전트' 선택지 (활성 에이전트만)."""
    return db.scalars(select(Agent).where(Agent.is_active).order_by(Agent.id)).all()


@router.post('/self/register', response_model=SelfProfile, status_code=201, tags=['self'])
def self_register(body: SelfRegister, request: Request, response: Response, db: Session = DB):
    """스스로 등록. 관리자가 승인하고 정책을 정하기 전까지는 모든 접근이 차단된다. 같은 ID는 409."""
    if not body.agent_ids:
        raise ApiError(422, 'validation_error', 'Select at least one agent')
    active = set(db.scalars(select(Agent.id).where(Agent.is_active)))
    for agent_id in body.agent_ids:
        if agent_id not in active:
            raise ApiError(422, 'invalid_reference', f'agent_ids refers to a missing agent: {agent_id}')
    data = AgentUserCreate(**body.model_dump()).model_dump()
    user = crud.create(db, AgentUser(**data, is_approved=False))
    _set_cookie(request, response, sessions.USER_COOKIE, sessions.sign('user', user.id))
    return _profile(db, user)


@router.post('/self/login', response_model=SelfProfile, tags=['self'])
def self_login(body: SelfLogin, request: Request, response: Response, db: Session = DB):
    """사용자 ID·이름·부서가 등록한 값과 모두 같으면 로그인. 무엇이 틀렸는지는 알려 주지 않는다."""
    user = db.get(AgentUser, body.id)
    if user is None or user.name != body.name or user.department != body.department:
        raise ApiError(401, 'login_failed', 'User ID, name or department does not match')
    _set_cookie(request, response, sessions.USER_COOKIE, sessions.sign('user', user.id))
    return _profile(db, user)


@router.get('/self/me', response_model=SelfProfile, tags=['self'])
def self_me(request: Request, db: Session = DB):
    user_id = sessions.verify('user', request.cookies.get(sessions.USER_COOKIE))
    user = db.get(AgentUser, user_id) if user_id else None
    if user is None:
        raise _not_authenticated()
    return _profile(db, user)


@router.post('/self/logout', status_code=204, tags=['self'])
def self_logout():
    response = Response(status_code=204)
    response.delete_cookie(sessions.USER_COOKIE, path='/')
    return response
