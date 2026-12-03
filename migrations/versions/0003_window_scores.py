"""Learned behavior model: window_scores table and the BEHAVIOR_ANOMALY alert rule.

docs/ANOMALY_DETECTION.md 12절. downgrade는 window_scores와 BEHAVIOR_ANOMALY 알림을 삭제하므로
데이터 보존 환경에서 실행하지 않는다.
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
                               "rule_id IN ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR', 'BEHAVIOR_ANOMALY')")
    op.create_table(
        'window_scores',
        sa.Column('score_id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.String(128), nullable=False),
        sa.Column('agent_id', sa.String(128), nullable=False),
        sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('call_count', sa.Integer(), nullable=False),
        sa.Column('result', sa.String(16), nullable=False),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('threshold', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('user_id', 'agent_id', 'window_start', name='uq_score_window'),
        sa.CheckConstraint("result IN ('normal', 'anomalous', 'no_model')", name='ck_score_result'),
        sa.CheckConstraint("(result = 'no_model') = (score IS NULL) AND (score IS NULL) = (threshold IS NULL)",
                           name='ck_score_value'),
        sa.CheckConstraint('call_count >= 1', name='ck_score_calls'),
    )


def downgrade():
    op.drop_table('window_scores')
    op.execute("DELETE FROM anomaly_alerts WHERE rule_id = 'BEHAVIOR_ANOMALY'")
    op.drop_constraint('ck_alert_rule', 'anomaly_alerts', type_='check')
    op.create_check_constraint('ck_alert_rule', 'anomaly_alerts',
                               "rule_id IN ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR')")
