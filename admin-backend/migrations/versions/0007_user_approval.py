"""사용자 승인: 스스로 등록한 사용자는 관리자가 승인하기 전까지 모든 접근이 차단된다.

기존 사용자는 관리자가 만든 것이므로 승인된 것으로 둔다 (server_default true).
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('agent_user', sa.Column('is_approved', sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade():
    op.drop_column('agent_user', 'is_approved')
