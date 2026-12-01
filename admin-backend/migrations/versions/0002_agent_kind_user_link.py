"""에이전트를 종류 단위로 바꾸고, 사용자-에이전트 연결·이메일·토큰 자리를 사용자로 옮긴다."""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('agent_user', sa.Column('email', sa.String(254), nullable=True))
    op.add_column('agent_user', sa.Column('agent_ids', sa.JSON(), nullable=False, server_default='[]'))
    op.add_column('agent_user', sa.Column('token_hash', sa.String(128), nullable=True))

    # 기존 소유 관계는 사용자 쪽 연결 목록으로 옮긴다
    conn = op.get_bind()
    links: dict[str, list[str]] = {}
    for agent_id, owner in conn.execute(sa.text('SELECT id, owner_user_id FROM agent ORDER BY id')):
        links.setdefault(owner, []).append(agent_id)
    user = sa.table('agent_user', sa.column('id', sa.String), sa.column('agent_ids', sa.JSON))
    for owner, agent_ids in links.items():
        conn.execute(user.update().where(user.c.id == owner).values(agent_ids=agent_ids))

    op.drop_index('ix_agent_owner_user_id', table_name='agent')
    with op.batch_alter_table('agent') as batch:
        batch.drop_constraint('ck_agent_type', type_='check')
        batch.drop_column('owner_user_id')
        batch.drop_column('token_hash')
        batch.drop_column('type')


def downgrade():
    # 소유자 한 명 구조로는 되돌릴 수 없어 에이전트 행은 비운다
    op.execute('DELETE FROM agent')
    with op.batch_alter_table('agent') as batch:
        batch.add_column(sa.Column('type', sa.String(32), nullable=False))
        batch.add_column(sa.Column('token_hash', sa.String(128), nullable=True))
        batch.add_column(sa.Column('owner_user_id', sa.String(128), sa.ForeignKey('agent_user.id'), nullable=False))
        batch.create_check_constraint('ck_agent_type', "type IN ('claude_code')")
    op.create_index('ix_agent_owner_user_id', 'agent', ['owner_user_id'])
    op.drop_column('agent_user', 'token_hash')
    op.drop_column('agent_user', 'agent_ids')
    op.drop_column('agent_user', 'email')
