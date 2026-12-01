"""접근 정책: 주체 하나·서버 하나 구조를 (사용자·부서) × 에이전트 × 서버 다중 선택으로 바꾼다.

판정 규칙과 범위가 달라 기존 정책은 옮기지 않고 비운다 (로컬 개발 데이터만 있음).
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade():
    op.drop_table('access_policy')
    op.create_table(
        'access_policy',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('effect', sa.String(8), nullable=False),
        sa.Column('priority', sa.Integer(), nullable=False),
        sa.Column('all_users', sa.Boolean(), nullable=False),
        sa.Column('user_ids', sa.JSON(), nullable=False),
        sa.Column('departments', sa.JSON(), nullable=False),
        sa.Column('all_agents', sa.Boolean(), nullable=False),
        sa.Column('agent_ids', sa.JSON(), nullable=False),
        sa.Column('all_servers', sa.Boolean(), nullable=False),
        sa.Column('server_ids', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("effect IN ('ALLOW', 'DENY')", name='ck_policy_effect'),
        sa.CheckConstraint('priority BETWEEN 0 AND 10000', name='ck_policy_priority'),
    )


def downgrade():
    op.drop_table('access_policy')
    op.create_table(
        'access_policy',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('subject_type', sa.String(16), nullable=False),
        sa.Column('subject_id', sa.String(128), nullable=False),
        sa.Column('target_server_id', sa.String(128), sa.ForeignKey('target_server.id'), nullable=False),
        sa.Column('scope_type', sa.String(16), nullable=False),
        sa.Column('scope_value', sa.String(128), nullable=True),
        sa.Column('effect', sa.String(8), nullable=False),
        sa.Column('priority', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("subject_type IN ('USER', 'AGENT')", name='ck_policy_subject_type'),
        sa.CheckConstraint("scope_type IN ('DATABASE')", name='ck_policy_scope_type'),
        sa.CheckConstraint("effect IN ('ALLOW', 'DENY')", name='ck_policy_effect'),
        sa.CheckConstraint('priority BETWEEN 0 AND 10000', name='ck_policy_priority'),
    )
    op.create_index('ix_policy_subject', 'access_policy', ['subject_type', 'subject_id'])
    op.create_index('ix_access_policy_target_server_id', 'access_policy', ['target_server_id'])
