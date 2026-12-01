"""control_db 데이터 모델 (11_관리자백엔드.md 4절).

PostgreSQL 전용 타입을 쓰지 않아 단위 테스트는 SQLite에서도 돈다.
admin_account(관리자 로그인, T-03)는 인증 작업 때 추가한다.
"""
import uuid
from datetime import datetime

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, Uuid,
                        func, true)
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
    # TODO(T-03 토큰 발급): opaque token의 해시만 저장. 발급·폐기 API는 인증 작업 때 추가.
    token_hash: Mapped[str | None] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    @property
    def has_token(self) -> bool:
        return self.token_hash is not None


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
    """주체(사용자 또는 에이전트) × 대상 서버 → 허용/차단."""
    __tablename__ = 'access_policy'
    __table_args__ = (
        CheckConstraint("subject_type IN ('USER', 'AGENT')", name='ck_policy_subject_type'),
        # TODO(Q1 권한 단위): SCHEMA/TABLE 단위는 확정 후 추가. 지금은 DATABASE만.
        CheckConstraint("scope_type IN ('DATABASE')", name='ck_policy_scope_type'),
        CheckConstraint("effect IN ('ALLOW', 'DENY')", name='ck_policy_effect'),
        CheckConstraint('priority BETWEEN 0 AND 10000', name='ck_policy_priority'),
        Index('ix_policy_subject', 'subject_type', 'subject_id'),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # USER면 agent_user.id, AGENT면 agent.id (대상 테이블이 달라 FK 대신 API에서 존재 여부 검사)
    subject_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_server_id: Mapped[str] = mapped_column(ForeignKey('target_server.id'), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False, default='DATABASE')
    # NULL이면 서버 전체, 값이 있으면 그 데이터베이스에만 적용
    scope_value: Mapped[str | None] = mapped_column(String(128))
    effect: Mapped[str] = mapped_column(String(8), nullable=False)
    # 숫자가 작을수록 먼저 본다. 결과(DENY 우선)는 바꾸지 않고, 어느 정책이 적용됐는지 고를 때만 쓴다.
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    description: Mapped[str | None] = mapped_column(Text)
