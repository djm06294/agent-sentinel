import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.database import get_db
from app.main import app


@pytest.fixture
def payload():
    return json.loads(Path('examples/01_read.json').read_text(encoding='utf-8'))


@pytest.fixture
def postgres_engine():
    """별도 *_test PostgreSQL DB에 최신 스키마를 적용한 엔진. 미설정이면 skip."""
    value = os.environ.get('TEST_DATABASE_URL')
    if not value:
        pytest.skip('TEST_DATABASE_URL is not configured; real PostgreSQL required')
    url = make_url(value)
    if (url.drivername != 'postgresql+psycopg' or not url.database
            or not url.database.endswith('_test')
            or url.database == get_settings().postgres_db):
        pytest.fail('Use a separate PostgreSQL database ending in _test')
    engine = create_engine(url, hide_parameters=True)
    with engine.begin() as connection:
        config = Config('alembic.ini')
        config.attributes['connection'] = connection
        command.upgrade(config, 'head')
    yield engine
    engine.dispose()


@pytest.fixture
def postgres_client(postgres_engine):
    """실제 PostgreSQL에 붙은 API 클라이언트와 세션. 서비스의 commit은 savepoint만 풀고 끝에 전부 롤백한다."""
    with postgres_engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode='create_savepoint', expire_on_commit=False) as session:
            app.dependency_overrides[get_db] = lambda: session
            try:
                with TestClient(app) as client:
                    yield client, session
            finally:
                app.dependency_overrides.clear()
        transaction.rollback()


@pytest.fixture
def connection(postgres_engine):
    """테스트 하나를 외부 트랜잭션에 가둔다. DDL·삽입 모두 롤백되어 테스트 DB는 그대로 남는다."""
    with postgres_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()
