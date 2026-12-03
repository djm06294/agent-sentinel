"""이상탐지 스키마 0002 (docs/ANOMALY_DETECTION.md 6절): 마이그레이션 왕복, 모델 일치, 제약 조건."""
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import CheckConstraint, func, insert, inspect, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.db.models import AnomalyAlert, Base, DetectorState, WindowScore

pytestmark = pytest.mark.integration

START = datetime(2026, 12, 1, 5, 10, tzinfo=timezone.utc)


def alert(**changes):
    values = {
        'rule_id': 'CALL_SPIKE', 'user_id': 'test-user', 'agent_id': 'test-agent',
        'window_start': START, 'window_end': START + timedelta(minutes=10),
        'event_count': 47, 'threshold': 20,
        'baseline': {'type': 'subject', 'active_windows': 86, 'active_days': 9, 'mean': 8.0, 'std': 4.0},
        'first_event_at': START + timedelta(seconds=4),
        'last_event_at': START + timedelta(minutes=8, seconds=52),
    }
    values.update(changes)
    return values


def alembic_config(connection):
    config = Config('alembic.ini')
    config.attributes['connection'] = connection
    return config


def schema(connection):
    inspector = inspect(connection)
    return set(inspector.get_table_names()), {i['name'] for i in inspector.get_indexes('behavior_logs')}


def test_migration_roundtrip(connection):
    config = alembic_config(connection)
    tables, log_indexes = schema(connection)
    assert {'anomaly_alerts', 'detector_state', 'window_scores'} <= tables
    assert 'ix_logs_received' in log_indexes

    command.downgrade(config, '0001')
    tables, log_indexes = schema(connection)
    assert not {'anomaly_alerts', 'detector_state', 'window_scores'} & tables
    assert 'ix_logs_received' not in log_indexes
    assert 'behavior_logs' in tables

    command.upgrade(config, 'head')
    tables, log_indexes = schema(connection)
    assert {'anomaly_alerts', 'detector_state', 'window_scores'} <= tables
    assert 'ix_logs_received' in log_indexes


def test_models_match_migration(connection):
    assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    # autogenerate는 CHECK 제약을 비교하지 않으므로 이름을 따로 맞춘다.
    inspector = inspect(connection)
    for name, table in Base.metadata.tables.items():
        in_db = {c['name'] for c in inspector.get_check_constraints(name)}
        in_model = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
        assert in_db == in_model, name


def test_alert_defaults(connection):
    alert_id = connection.scalar(insert(AnomalyAlert).values(**alert()).returning(AnomalyAlert.alert_id))
    row = connection.execute(select(AnomalyAlert).where(AnomalyAlert.alert_id == alert_id)).one()
    assert row.status == 'open'
    assert row.reviewed_at is None
    assert row.created_at is not None and row.updated_at is not None
    assert row.baseline['mean'] == 8.0


def test_alert_upsert_keeps_review(connection):
    """탐지기 UPSERT: 같은 항목·주체·구간이면 건수만 갱신하고 관리자 판정은 유지한다."""
    alert_id = connection.scalar(insert(AnomalyAlert).values(**alert()).returning(AnomalyAlert.alert_id))
    connection.execute(update(AnomalyAlert).where(AnomalyAlert.alert_id == alert_id)
                       .values(status='suspicious', reviewed_at=func.now()))
    later = START + timedelta(minutes=9, seconds=30)
    statement = pg_insert(AnomalyAlert).values(**alert(event_count=52, threshold=25, last_event_at=later))
    connection.execute(statement.on_conflict_do_update(constraint='uq_alert_window', set_={
        'event_count': statement.excluded.event_count,
        'last_event_at': statement.excluded.last_event_at,
        'updated_at': func.now(),
    }))
    rows = connection.execute(select(AnomalyAlert).where(AnomalyAlert.user_id == 'test-user')).all()
    assert len(rows) == 1
    row = rows[0]
    assert (row.alert_id, row.event_count, row.last_event_at) == (alert_id, 52, later)
    assert (row.status, row.threshold) == ('suspicious', 20)
    assert row.reviewed_at is not None


def violated(connection, values):
    """values를 넣으면 실패해야 한다. 걸린 제약 이름을 돌려준다."""
    with pytest.raises(IntegrityError) as caught:
        with connection.begin_nested():
            connection.execute(insert(AnomalyAlert).values(**values))
    return caught.value.orig.diag.constraint_name


def test_alert_unique_window(connection):
    connection.execute(insert(AnomalyAlert).values(**alert()))
    # 다른 항목이나 다른 주체는 같은 구간이어도 따로 저장된다.
    connection.execute(insert(AnomalyAlert).values(**alert(rule_id='FAILURE_SPIKE', event_count=12, threshold=5)))
    connection.execute(insert(AnomalyAlert).values(**alert(agent_id='other-agent')))
    assert violated(connection, alert()) == 'uq_alert_window'


@pytest.mark.parametrize('change, constraint', [
    ({'rule_id': 'REPEATED_DENIAL'}, 'ck_alert_rule'),
    ({'status': 'acknowledged', 'reviewed_at': START}, 'ck_alert_status'),
    ({'status': 'normal'}, 'ck_alert_review'),
    ({'status': 'suspicious'}, 'ck_alert_review'),
    ({'reviewed_at': START}, 'ck_alert_review'),
    ({'threshold': 0, 'event_count': 0}, 'ck_alert_count'),
    ({'event_count': 19}, 'ck_alert_count'),
    ({'window_end': START}, 'ck_alert_events'),
    ({'first_event_at': START - timedelta(seconds=1)}, 'ck_alert_events'),
    ({'last_event_at': START + timedelta(minutes=10)}, 'ck_alert_events'),
    ({'first_event_at': START + timedelta(minutes=9), 'last_event_at': START + timedelta(minutes=1)},
     'ck_alert_events'),
    ({'baseline': []}, 'ck_alert_baseline'),
], ids=lambda value: ','.join(value) if isinstance(value, dict) else value)
def test_alert_constraints(connection, change, constraint):
    assert violated(connection, alert(**change)) == constraint


@pytest.mark.parametrize('status', ['normal', 'suspicious'])
def test_alert_reviewed(connection, status):
    connection.execute(insert(AnomalyAlert).values(**alert(status=status, reviewed_at=START + timedelta(hours=1))))


def test_model_downgrade_keeps_other_alerts(connection):
    connection.execute(insert(AnomalyAlert).values(**alert(rule_id='BEHAVIOR_ANOMALY', threshold=1)))
    connection.execute(insert(AnomalyAlert).values(**alert()))
    command.downgrade(alembic_config(connection), '0002')
    assert 'window_scores' not in schema(connection)[0]
    assert [row.rule_id for row in connection.execute(select(AnomalyAlert.rule_id))] == ['CALL_SPIKE']
    assert violated(connection, alert(rule_id='BEHAVIOR_ANOMALY', threshold=1)) == 'ck_alert_rule'


def score(**changes):
    return {'user_id': 'u', 'agent_id': 'a', 'window_start': START, 'call_count': 5, 'result': 'normal',
            'score': 1.2, 'threshold': 3.0, **changes}


@pytest.mark.parametrize('change', [
    {}, {'result': 'anomalous', 'score': 7.5}, {'result': 'no_model', 'score': None, 'threshold': None},
], ids=['normal', 'anomalous', 'no_model'])
def test_score_rows(connection, change):
    connection.execute(insert(WindowScore).values(**score(**change)))


@pytest.mark.parametrize('change, constraint', [
    ({'result': 'maybe'}, 'ck_score_result'),
    ({'score': None, 'threshold': None}, 'ck_score_value'),
    ({'result': 'no_model'}, 'ck_score_value'),
    ({'threshold': None}, 'ck_score_value'),
    ({'call_count': 0}, 'ck_score_calls'),
])
def test_score_constraints(connection, change, constraint):
    with pytest.raises(IntegrityError) as caught:
        with connection.begin_nested():
            connection.execute(insert(WindowScore).values(**score(**change)))
    assert caught.value.orig.diag.constraint_name == constraint


def test_one_score_per_window(connection):
    connection.execute(insert(WindowScore).values(**score()))
    with pytest.raises(IntegrityError) as caught:
        with connection.begin_nested():
            connection.execute(insert(WindowScore).values(**score(result='anomalous', score=9.0)))
    assert caught.value.orig.diag.constraint_name == 'uq_score_window'


def test_detector_state_checkpoint(connection):
    first = START
    connection.execute(insert(DetectorState).values(name='default', last_received_at=first))
    statement = pg_insert(DetectorState).values(name='default', last_received_at=first + timedelta(seconds=30))
    connection.execute(statement.on_conflict_do_update(index_elements=['name'], set_={
        'last_received_at': statement.excluded.last_received_at, 'updated_at': func.now()}))
    rows = connection.execute(select(DetectorState)).all()
    assert [(r.name, r.last_received_at) for r in rows] == [('default', first + timedelta(seconds=30))]
    assert rows[0].updated_at is not None
