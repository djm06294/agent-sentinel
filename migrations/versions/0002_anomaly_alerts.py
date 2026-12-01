"""Anomaly detection: alerts, detector checkpoint, received_at index.

docs/ANOMALY_DETECTION.md 6절. 기존 behavior_logs 컬럼은 바꾸지 않는다.
downgrade는 anomaly_alerts와 detector_state를 삭제하므로 데이터 보존 환경에서 실행하지 않는다.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_logs_received', 'behavior_logs', ['received_at'])

    op.create_table(
        'anomaly_alerts',
        sa.Column('alert_id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('rule_id', sa.String(64), nullable=False),
        sa.Column('user_id', sa.String(128), nullable=False),
        sa.Column('agent_id', sa.String(128), nullable=False),
        sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('window_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_count', sa.Integer(), nullable=False),
        sa.Column('threshold', sa.Integer(), nullable=False),
        sa.Column('baseline', postgresql.JSONB(), nullable=False),
        sa.Column('first_event_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_event_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(16), server_default='open', nullable=False),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('rule_id', 'user_id', 'agent_id', 'window_start', name='uq_alert_window'),
        sa.CheckConstraint("rule_id IN ('CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR')", name='ck_alert_rule'),
        sa.CheckConstraint("status IN ('open', 'normal', 'suspicious')", name='ck_alert_status'),
        sa.CheckConstraint('threshold >= 1 AND event_count >= threshold', name='ck_alert_count'),
        sa.CheckConstraint('window_start <= first_event_at AND first_event_at <= last_event_at '
                           'AND last_event_at < window_end', name='ck_alert_events'),
        sa.CheckConstraint("(status <> 'open') = (reviewed_at IS NOT NULL)", name='ck_alert_review'),
        sa.CheckConstraint("jsonb_typeof(baseline) = 'object'", name='ck_alert_baseline'),
    )
    for name, columns in (
        ('ix_alerts_time', ['window_start', 'alert_id']),
        ('ix_alerts_status_time', ['status', 'window_start']),
        ('ix_alerts_subject_status', ['user_id', 'agent_id', 'status']),
    ):
        op.create_index(name, 'anomaly_alerts', columns)

    op.create_table(
        'detector_state',
        sa.Column('name', sa.String(64), primary_key=True),
        sa.Column('last_received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table('detector_state')
    op.drop_table('anomaly_alerts')
    op.drop_index('ix_logs_received', table_name='behavior_logs')
