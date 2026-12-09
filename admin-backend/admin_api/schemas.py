"""요청·응답 형식. Enum 값은 00_공통_인터페이스 3절 규칙대로 대문자."""
import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from admin_api.tokens import TOKEN_DAYS_DEFAULT, TOKEN_DAYS_MAX

# 행동 로그 API(app/schemas/log.py)와 같은 식별자 규칙
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128,
                                             pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]*$')]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]

Effect = Literal['ALLOW', 'DENY']
# 에이전트 종류. Gateway가 MCP clientInfo로 알아낸 값과 같아야 한다 (mcp-gateway/src/agent-kind.ts).
AgentKind = Literal['claude_code', 'cursor', 'codex']
DbType = Literal['POSTGRESQL', 'MYSQL', 'MARIADB', 'SQLSERVER', 'SQLITE', 'ORACLE']
McpType = Literal['DBHUB']
# 사용자가 고르는 부서. 화면(admin-frontend/src/lib/api.ts DEPARTMENTS)과 같은 순서·값이어야 한다.
DEPARTMENTS = ('연구개발팀', '생산관리팀', '품질관리팀', '구매팀', '경영지원팀')
Department = Literal[DEPARTMENTS]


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
    department: Department | None = None
    agent_ids: list[Identifier] = []
    is_active: bool = True


class AgentUserUpdate(Patch):
    non_nullable = frozenset({'name', 'agent_ids', 'is_active', 'is_approved'})
    name: Name | None = None
    department: Department | None = None
    agent_ids: list[Identifier] | None = None
    is_active: bool | None = None
    is_approved: bool | None = None


class AgentUserRead(Output):
    id: str
    name: str
    department: str | None
    agent_ids: list[str]
    is_active: bool
    is_approved: bool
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


# ── 접근 정책 (B-05, 권한 고도화 PR A) ─────────────────────
Priority = Annotated[int, Field(ge=0, le=10000)]
# 정책 대상 필드. "전체"가 아니면 목록이 하나 이상 있어야 한다 (crud.policy_targets에서 합친 결과로 검사).
POLICY_TARGET_FIELDS = ('all_users', 'user_ids', 'departments', 'all_agents', 'agent_ids',
                        'all_servers', 'server_ids', 'all_schemas', 'schema_names', 'all_tables', 'table_names')
PermissionLevel = Literal['NO_ACCESS', 'READ_ONLY', 'READ_WRITE', 'ADMIN']


def _lower(value: object) -> object:
    # 스키마·테이블 이름은 소문자로 저장한다 (따옴표 없이 쓴 이름과 같은 규칙)
    return value.lower() if isinstance(value, str) else value


SchemaName = Annotated[str, BeforeValidator(_lower),
                       StringConstraints(pattern=r'^[a-z_][a-z0-9_$]{0,62}$')]
TableName = Annotated[str, BeforeValidator(_lower),
                      StringConstraints(pattern=r'^[a-z_][a-z0-9_$]{0,62}\.[a-z_][a-z0-9_$]{0,62}$')]


class PolicyCreate(Input):
    name: Name
    permission_level: PermissionLevel = 'READ_ONLY'
    priority: Priority = 100
    all_users: bool = False
    user_ids: list[Identifier] = []
    departments: list[Name] = []
    all_agents: bool = False
    agent_ids: list[Identifier] = []
    all_servers: bool = False
    server_ids: list[Identifier] = []
    all_schemas: bool = True
    schema_names: list[SchemaName] = []
    all_tables: bool = True
    table_names: list[TableName] = []
    is_active: bool = True
    description: Description | None = None


class PolicyUpdate(Patch):
    non_nullable = frozenset({'name', 'permission_level', 'priority', 'is_active', 'all_schemas', 'schema_names',
                              'all_tables', 'table_names', *POLICY_TARGET_FIELDS})
    name: Name | None = None
    permission_level: PermissionLevel | None = None
    priority: Priority | None = None
    all_users: bool | None = None
    user_ids: list[Identifier] | None = None
    departments: list[Name] | None = None
    all_agents: bool | None = None
    agent_ids: list[Identifier] | None = None
    all_servers: bool | None = None
    server_ids: list[Identifier] | None = None
    all_schemas: bool | None = None
    schema_names: list[SchemaName] | None = None
    all_tables: bool | None = None
    table_names: list[TableName] | None = None
    is_active: bool | None = None
    description: Description | None = None


class PolicyRead(Output):
    id: uuid.UUID
    name: str
    permission_level: str
    priority: int
    all_users: bool
    user_ids: list[str]
    departments: list[str]
    all_agents: bool
    agent_ids: list[str]
    all_servers: bool
    server_ids: list[str]
    all_schemas: bool
    schema_names: list[str]
    all_tables: bool
    table_names: list[str]
    is_active: bool
    description: str | None
    created_by: str | None
    updated_by: str | None


# ── 정책 확인 (B-06, 권한 고도화) ─────────────────────────
class TableAccess(Input):
    """SQL 한 번이 테이블 하나에 하는 일. table은 '스키마.테이블' 또는 'other'(규칙 밖 이름)."""
    table: str
    kind: Literal['read', 'insert', 'update', 'delete', 'ddl']


PolicyAction = Literal['identity', 'search', 'read', 'insert', 'update', 'delete', 'ddl', 'privilege',
                       'copy', 'other', 'unknown']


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
    # identity: initialize처럼 SQL이 없는 요청 (사용자·에이전트·서버만 확인)
    action: PolicyAction = 'identity'
    tables: list[TableAccess] = []
    # 관리자 웹 '정책 시험'용. 있으면 서버가 직접 분석해서 action과 tables를 덮어쓴다.
    sql: str | None = None


DenyReason = Literal['NO_MATCHING_POLICY', 'UNKNOWN_USER', 'USER_INACTIVE', 'USER_NOT_APPROVED',
                     'UNKNOWN_AGENT', 'AGENT_INACTIVE', 'AGENT_NOT_ASSIGNED', 'UNKNOWN_SERVER', 'SERVER_INACTIVE', 'TABLE_NOT_ALLOWED',
                     'TABLE_NO_ACCESS', 'INSUFFICIENT_PERMISSION', 'ACTION_NOT_ALLOWED', 'DDL_DISABLED',
                     'SQL_UNPARSABLE', 'TABLE_NAME_UNSUPPORTED']


class PolicyCheckResponse(BaseModel):
    decision: Effect
    reason: DenyReason | None = None
    message: str | None = None            # 한국어 설명. 서버가 만든다.
    policy_id: uuid.UUID | None = None    # 결정에 쓰인 정책 (차단이면 차단을 만든 정책)
    policy_name: str | None = None
    table: str | None = None              # 차단된 테이블
    required_level: PermissionLevel | None = None
    granted_level: PermissionLevel | None = None
    route: Literal['ro', 'rw'] | None = None  # 허용일 때 보낼 연결
    action: str | None = None
    tables: list[TableAccess] = []        # 분석 결과 (정책 시험 화면 표시용)
