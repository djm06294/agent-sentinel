from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from app.db.models import BehaviorLog

pytestmark = pytest.mark.integration


def test_postgres_roundtrip_order_duplicate(postgres_client, payload):
    client, session = postgres_client
    payload['session_id'] = 'test-' + uuid4().hex
    assert client.get('/ready').status_code == 200
    saved = []
    for sequence in [2, 0, 1]:
        payload['sequence_no'] = sequence
        response = client.post('/api/v1/logs', json=payload)
        assert response.status_code == 201
        data = response.json()['data']
        saved.append(data)
        assert client.get('/api/v1/logs/' + data['log_id']).json()['data'] == data
        row = session.get(BehaviorLog, UUID(data['log_id']))
        assert row.metadata_json == payload['metadata']
        assert row.timestamp.tzinfo is not None
    assert client.post('/api/v1/logs', json=payload).status_code == 409
    sequences = session.scalars(select(BehaviorLog.sequence_no).where(
        BehaviorLog.session_id == payload['session_id']).order_by(BehaviorLog.sequence_no)).all()
    assert sequences == [0, 1, 2]
    assert client.get('/api/v1/logs/' + str(uuid4())).status_code == 404
    assert session.scalar(text('SELECT count(*) FROM behavior_logs WHERE session_id = :sid'),
                          {'sid': payload['session_id']}) == 3
