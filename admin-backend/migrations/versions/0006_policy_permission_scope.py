"""정책: 허용/차단(effect)을 권한 수준(permission_level)으로 바꾸고, 스키마·테이블 범위와 작성자·수정자를 더한다.

기존 행은 지금 동작을 그대로 옮긴다. 지금 DB 계정은 읽기 전용이라 ALLOW는 실제로 읽기만 허용했으므로 READ_ONLY로,
DENY는 NO_ACCESS로 바꾼다. 기존 정책은 모든 스키마·모든 테이블에 걸린다.
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

LEVELS = ('NO_ACCESS', 'READ_ONLY', 'READ_WRITE', 'ADMIN')


def upgrade():
    # 1. 새 컬럼 (permission_level은 채울 때까지 비워 둔다)
    with op.batch_alter_table('access_policy') as batch:
        batch.add_column(sa.Column('permission_level', sa.String(16), nullable=True))
        batch.add_column(sa.Column('all_schemas', sa.Boolean(), server_default=sa.true(), nullable=False))
        batch.add_column(sa.Column('schema_names', sa.JSON(), server_default='[]', nullable=False))
        batch.add_column(sa.Column('all_tables', sa.Boolean(), server_default=sa.true(), nullable=False))
        batch.add_column(sa.Column('table_names', sa.JSON(), server_default='[]', nullable=False))
        batch.add_column(sa.Column('created_by', sa.String(128), nullable=True))
        batch.add_column(sa.Column('updated_by', sa.String(128), nullable=True))

    # 2. 기존 허용·차단을 수준으로 옮긴다
    op.execute("UPDATE access_policy SET permission_level = CASE effect WHEN 'ALLOW' THEN 'READ_ONLY' ELSE 'NO_ACCESS' END")

    # 3. 제약을 바꾸고 effect를 지운다. ck_policy_effect는 effect를 참조하므로 먼저 지운다.
    with op.batch_alter_table('access_policy') as batch:
        batch.drop_constraint('ck_policy_effect', type_='check')
        batch.alter_column('permission_level', existing_type=sa.String(16), nullable=False)
        batch.create_check_constraint('ck_policy_permission_level', f'permission_level IN {LEVELS}')
        batch.drop_column('effect')


def downgrade():
    with op.batch_alter_table('access_policy') as batch:
        batch.add_column(sa.Column('effect', sa.String(8), nullable=True))

    op.execute("UPDATE access_policy SET effect = CASE permission_level WHEN 'NO_ACCESS' THEN 'DENY' ELSE 'ALLOW' END")

    with op.batch_alter_table('access_policy') as batch:
        batch.alter_column('effect', existing_type=sa.String(8), nullable=False)
        batch.create_check_constraint('ck_policy_effect', "effect IN ('ALLOW', 'DENY')")
        batch.drop_constraint('ck_policy_permission_level', type_='check')
        batch.drop_column('updated_by')
        batch.drop_column('created_by')
        batch.drop_column('table_names')
        batch.drop_column('all_tables')
        batch.drop_column('schema_names')
        batch.drop_column('all_schemas')
        batch.drop_column('permission_level')
