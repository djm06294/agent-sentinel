"""마이그레이션 0006: effect → permission_level 옮기기와 되돌리기 (명세 A-1)."""
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from admin_api.config import get_settings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db_url(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path / "control.db"}'
    monkeypatch.setenv('ADMIN_DATABASE_URL', url)
    get_settings.cache_clear()
    yield url
    get_settings.cache_clear()


def alembic_config() -> Config:
    config = Config(str(ROOT / 'alembic.ini'))
    config.set_main_option('script_location', str(ROOT / 'migrations'))
    return config


def insert_policy(conn, name: str, effect: str) -> None:
    conn.execute(text(
        'INSERT INTO access_policy (id, name, effect, priority, all_users, user_ids, departments, all_agents, '
        'agent_ids, all_servers, server_ids, is_active) VALUES (:id, :name, :effect, 100, 0, \'[]\', \'[]\', 0, '
        '\'[]\', 0, \'[]\', 1)'), {'id': uuid.uuid4().hex, 'name': name, 'effect': effect})


def test_upgrade_converts_effect_and_downgrade_restores_it(db_url):
    config = alembic_config()
    command.upgrade(config, '0005')
    engine = create_engine(db_url)
    with engine.begin() as conn:
        insert_policy(conn, 'allow', 'ALLOW')
        insert_policy(conn, 'deny', 'DENY')

    command.upgrade(config, '0006')
    with engine.connect() as conn:
        rows = conn.execute(text(
            'SELECT name, permission_level, all_schemas, all_tables, schema_names, table_names '
            'FROM access_policy ORDER BY name')).all()
    assert rows == [('allow', 'READ_ONLY', 1, 1, '[]', '[]'), ('deny', 'NO_ACCESS', 1, 1, '[]', '[]')]

    command.downgrade(config, '0005')
    with engine.connect() as conn:
        rows = conn.execute(text('SELECT name, effect FROM access_policy ORDER BY name')).all()
    assert rows == [('allow', 'ALLOW'), ('deny', 'DENY')]
