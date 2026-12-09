"""토큰에 만료 시각을 두고, 1회용 등록 코드 테이블을 추가한다.

기존 토큰(token_hash가 있는 행)은 만료 시각이 비어 있으므로 게이트가 만료로 본다. 재발급하거나 등록 문자열을 써야 한다.
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('agent_user', sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'enrollment_code',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(128), sa.ForeignKey('agent_user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code_hash', sa.String(128), nullable=False, unique=True),
        sa.Column('token_days', sa.Integer(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('token_days BETWEEN 1 AND 365', name='ck_enroll_token_days'),
    )
    op.create_index('ix_enrollment_code_user_id', 'enrollment_code', ['user_id'])


def downgrade():
    op.drop_index('ix_enrollment_code_user_id', table_name='enrollment_code')
    op.drop_table('enrollment_code')
    op.drop_column('agent_user', 'token_expires_at')
