"""AI judgment: ai_judgments table and the AI_UNUSUAL alert rule.

docs/ANOMALY_DETECTION.md 12절. downgrade는 ai_judgments와 AI 알림을 삭제하므로 데이터 보존 환경에서 실행하지 않는다.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('ck_alert_rule', 'anomaly_alerts', type_='check')
    op.create_check_constraint('ck_alert_rule', 'anomaly_alerts',
                               "rule_id IN ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR', 'AI_UNUSUAL')")
    op.create_table(
        'ai_judgments',
        sa.Column('judgment_id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.String(128), nullable=False),
        sa.Column('agent_id', sa.String(128), nullable=False),
        sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('call_count', sa.Integer(), nullable=False),
        sa.Column('result', sa.String(16), nullable=False),
        sa.Column('model', sa.String(64), nullable=False),
        sa.Column('verdict', postgresql.JSONB(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), nullable=False),
        sa.Column('output_tokens', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('user_id', 'agent_id', 'window_start', name='uq_judgment_window'),
        sa.CheckConstraint("result IN ('usual', 'unusual', 'declined', 'invalid')", name='ck_judgment_result'),
        sa.CheckConstraint("(result IN ('usual', 'unusual')) = (verdict IS NOT NULL)", name='ck_judgment_verdict'),
    )
    op.create_index('ix_judgments_created', 'ai_judgments', ['created_at'])


def downgrade():
    op.drop_table('ai_judgments')
    op.execute("DELETE FROM anomaly_alerts WHERE rule_id = 'AI_UNUSUAL'")
    op.drop_constraint('ck_alert_rule', 'anomaly_alerts', type_='check')
    op.create_check_constraint('ck_alert_rule', 'anomaly_alerts',
                               "rule_id IN ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR')")
