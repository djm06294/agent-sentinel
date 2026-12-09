"""요청·응답 형식. Enum 값은 00_공통_인터페이스 3절 규칙대로 대문자."""
import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from admin_api.tokens import TOKEN_DAYS_DEFAULT, TOKEN_DAYS_MAX

# 행동 로그 API(app/schemas/log.py)와 같은 식별자 규칙
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128,
                                             pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]*$')]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254,
                                        pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')]

Effect = Literal['ALLOW', 'DENY']
# 에이전트 종류. Gateway가 MCP clientInfo로 알아낸 값과 같아야 한다 (mcp-gateway/src/agent-kind.ts).
AgentKind = Literal['claude_code', 'cursor', 'codex']
DbType = Literal['POSTGRESQL', 'MYSQL', 'MARIADB', 'SQLSERVER', 'SQLITE', 'ORACLE']
McpType = Literal['DBHUB']


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Patch(Input):
    """PATCH는 보낸 필드만 바꾼다. NOT NULL 컬럼에 null을 보내면 거부."""
    non_nullable: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode='after')
    def reject_null(self):
        for name in self.model_fields_set & self.non_nullable:
            if getattr(self, name) is None:
                raise ValueError(f'{name} cannot be null')
        return self

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True)


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    created_at: datetime
    updated_at: datetime


# ── 사용자 (B-02) ─────────────────────────────────────────
class AgentUserCreate(Input):
    id: Identifier
    name: Name
    email: Email | None = None
    department: Name | None = None
    agent_ids: list[Identifier] = []
    is_active: bool = True


class AgentUserUpdate(Patch):
    non_nullable = frozenset({'name', 'agent_ids', 'is_active'})
    name: Name | None = None
    email: Email | None = None
    department: Name | None = None
    agent_ids: list[Identifier] | None = None
    is_active: bool | None = None


class AgentUserRead(Output):
    id: str
    name: str
    email: str | None
    department: str | None
    agent_ids: list[str]
    is_active: bool
    has_token: bool
    token_expires_at: datetime | None = None


# ── 사용자 토큰·등록 코드 (B-06) ──────────────────────────
class TokenIssueRequest(Input):
    expires_in_days: int = Field(default=TOKEN_DAYS_DEFAULT, ge=1, le=TOKEN_DAYS_MAX)


class TokenExpiryUpdate(Input):
    """토큰 값은 그대로 두고 만료 시각만 바꾼다. 지금보다 뒤여야 한다."""
    expires_at: AwareDatetime


class TokenIssued(BaseModel):
    """발급 응답. token 원문은 이 응답에서만 보인다 (DB에는 해시만 저장)."""
    user_id: str
    token: str
    expires_at: datetime


class TokenStatus(BaseModel):
    user_id: str
    has_token: bool
    status: Literal['none', 'active', 'expired']
    expires_at: datetime | None


class EnrollmentIssued(BaseModel):
    """등록 문자열. 이 응답에서만 보인다. 코드는 10분 안에 한 번만 쓸 수 있다."""
    user_id: str
    enrollment: str
    code_expires_at: datetime
    token_expires_in_days: int


# ── 에이전트 종류 (B-03) ──────────────────────────────────


class AgentCreate(Input):
    id: AgentKind
    name: Name
    is_active: bool = True


class AgentUpdate(Patch):
    non_nullable = frozenset({'name', 'is_active'})
    name: Name | None = None
    is_active: bool | None = None


class AgentRead(Output):
    id: str
    name: str
    is_active: bool


# ── 대상 서버 (B-04) ──────────────────────────────────────
class ServerCreate(Input):
    id: Identifier
    name: Name
    db_type: DbType = 'POSTGRESQL'
    mcp_type: McpType = 'DBHUB'
    database: Identifier
    is_active: bool = True


class ServerUpdate(Patch):
    non_nullable = frozenset({'name', 'db_type', 'mcp_type', 'database', 'is_active'})
    name: Name | None = None
    db_type: DbType | None = None
    mcp_type: McpType | None = None
    database: Identifier | None = None
    is_active: bool | None = None


class ServerRead(Output):
    id: str
    name: str
    db_type: str
    mcp_type: str
    database: str
    is_active: bool


# ── 접근 정책 (B-05) ──────────────────────────────────────
# TODO(권한 고도화): 동작(조회/추가/수정/삭제)과 스키마·테이블 범위는 SQL 분석을 붙일 때 추가
Priority = Annotated[int, Field(ge=0, le=10000)]
# 정책 대상 필드. "전체"가 아니면 목록이 하나 이상 있어야 한다 (routes에서 합친 결과로 검사).
POLICY_TARGET_FIELDS = ('all_users', 'user_ids', 'departments', 'all_agents', 'agent_ids',
                        'all_servers', 'server_ids')


class PolicyCreate(Input):
    name: Name
    effect: Effect
    priority: Priority = 100
    all_users: bool = False
    user_ids: list[Identifier] = []
    departments: list[Name] = []
    all_agents: bool = False
    agent_ids: list[Identifier] = []
    all_servers: bool = False
    server_ids: list[Identifier] = []
    is_active: bool = True
    description: Description | None = None


class PolicyUpdate(Patch):
    non_nullable = frozenset({'name', 'effect', 'priority', 'is_active', *POLICY_TARGET_FIELDS})
    name: Name | None = None
    effect: Effect | None = None
    priority: Priority | None = None
    all_users: bool | None = None
    user_ids: list[Identifier] | None = None
    departments: list[Name] | None = None
    all_agents: bool | None = None
    agent_ids: list[Identifier] | None = None
    all_servers: bool | None = None
    server_ids: list[Identifier] | None = None
    is_active: bool | None = None
    description: Description | None = None


class PolicyRead(Output):
    id: uuid.UUID
    name: str
    effect: str
    priority: int
    all_users: bool
    user_ids: list[str]
    departments: list[str]
    all_agents: bool
    agent_ids: list[str]
    all_servers: bool
    server_ids: list[str]
    is_active: bool
    description: str | None


# ── 정책 확인 (B-06, 00번 7절) ────────────────────────────
class PolicyCheckRequest(BaseModel):
    # Gateway가 필드를 더 보내도 깨지지 않도록 모르는 필드는 무시
    model_config = ConfigDict(extra='ignore')
    user_id: Identifier
    agent_id: Identifier
    database: Identifier
    # Gateway가 대상 서버를 알면 지정. 없으면 database 이름으로 서버를 찾는다.
    server_id: Identifier | None = None
    session_id: str | None = None
    tool_name: str | None = None
    # TODO(권한 고도화): 동작·테이블 단위 정책이 생기면 판단에 사용
    action: str | None = None
    schemas: list[str] = []
    tables: list[str] = []


DenyReason = Literal['NO_MATCHING_POLICY', 'POLICY_DENY', 'UNKNOWN_USER', 'USER_INACTIVE',
                     'UNKNOWN_AGENT', 'AGENT_INACTIVE', 'AGENT_NOT_ASSIGNED', 'UNKNOWN_SERVER', 'SERVER_INACTIVE']


class PolicyCheckResponse(BaseModel):
    decision: Effect
    policy_id: uuid.UUID | None = None
    reason: DenyReason | None = None
