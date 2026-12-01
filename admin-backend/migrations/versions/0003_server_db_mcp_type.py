"""대상 서버: 주소·포트를 빼고 DB 종류와 연결 MCP를 기록한다."""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('target_server') as batch:
        batch.add_column(sa.Column('db_type', sa.String(16), nullable=False, server_default='POSTGRESQL'))
        batch.add_column(sa.Column('mcp_type', sa.String(16), nullable=False, server_default='DBHUB'))
        batch.drop_constraint('ck_server_port', type_='check')
        batch.drop_column('host')
        batch.drop_column('port')


def downgrade():
    with op.batch_alter_table('target_server') as batch:
        batch.add_column(sa.Column('host', sa.String(255), nullable=False, server_default='localhost'))
        batch.add_column(sa.Column('port', sa.Integer(), nullable=False, server_default='5432'))
        batch.create_check_constraint('ck_server_port', 'port BETWEEN 1 AND 65535')
        batch.drop_column('mcp_type')
        batch.drop_column('db_type')
