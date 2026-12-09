"""control_db 데이터 모델 (11_관리자백엔드.md 4절).

PostgreSQL 전용 타입을 쓰지 않아 단위 테스트는 SQLite에서도 돈다.
admin_account(관리자 로그인, T-03)는 인증 작업 때 추가한다.
"""
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, Uuid, func, true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class AgentUser(Timestamps, Base):
    """에이전트를 사용하는 사람. id가 행동 로그의 user_id와 같은 값이다."""
    __tablename__ = 'agent_user'
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))
    department: Mapped[str | None] = mapped_column(String(100))
    # 이 사용자가 쓸 수 있는 에이전트 종류(agent.id) 목록. 목록에 없는 에이전트로 오면 정책과 상관없이 차단.
    agent_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # 토큰 원문은 저장하지 않고 SHA-256 해시만 둔다. 발급·폐기는 routes.py의 /token 경로.
    token_hash: Mapped[str | None] = mapped_column(String(128))
    # 만료 시각(UTC). 비어 있는 토큰은 만료된 것으로 본다 (게이트가 거절).
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    @property
    def has_token(self) -> bool:
        return self.token_hash is not None


class EnrollmentCode(Base):
    """등록 코드의 해시. 1회용이고 짧게 산다. 원문은 발급 응답(등록 문자열)에서만 보인다.

    사용자는 등록 문자열을 에이전트에게 전하고, 에이전트가 게이트에 보내면 토큰이 발급된다.
    token_days는 그때 발급할 토큰의 기간이다.
    """
    __tablename__ = 'enrollment_code'
    __table_args__ = (CheckConstraint('token_days BETWEEN 1 AND 365', name='ck_enroll_token_days'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), ForeignKey('agent_user.id', ondelete='CASCADE'),
                                         nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    token_days: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Agent(Timestamps, Base):
    """에이전트 종류 (Claude Code, Cursor 등). id가 행동 로그의 agent_id와 같은 값이다.

    비활성이면 그 종류로 온 요청을 모두 차단한다 (Gateway를 거치는 요청만 해당).
    """
    __tablename__ = 'agent'
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class TargetServer(Timestamps, Base):
    """에이전트가 접근하는 대상 DB와 그 DB에 연결하는 MCP. 접속 정보(주소·비밀번호)는 Gateway 설정에 둔다."""
    __tablename__ = 'target_server'
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    db_type: Mapped[str] = mapped_column(String(16), nullable=False, default='POSTGRESQL')
    mcp_type: Mapped[str] = mapped_column(String(16), nullable=False, default='DBHUB')
    # Gateway가 server_id 없이 보내면 이 DB 이름으로 서버를 찾는다
    database: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class AccessPolicy(Timestamps, Base):
    """(사용자·부서) × 에이전트 × 대상 서버 → 허용/차단.

    all_*가 참이면 그 항목은 "전체", 거짓이면 목록에 든 것만 해당한다.
    목록은 JSON 배열로 두고 존재 여부는 API에서 검사한다 (사용자·에이전트·서버는 삭제 대신 비활성화).
    """
    __tablename__ = 'access_policy'
    __table_args__ = (
        CheckConstraint("effect IN ('ALLOW', 'DENY')", name='ck_policy_effect'),
        CheckConstraint('priority BETWEEN 0 AND 10000', name='ck_policy_priority'),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    effect: Mapped[str] = mapped_column(String(8), nullable=False)
    # 숫자가 작을수록 먼저 본다. 맞는 정책 중 가장 작은 숫자의 정책이 결과를 정한다.
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    all_users: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    departments: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    all_agents: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    agent_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    all_servers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    server_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    description: Mapped[str | None] = mapped_column(Text)
