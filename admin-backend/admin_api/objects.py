"""업무 DB의 테이블 목록 (정책 화면의 스키마·테이블 선택용, 명세 E-1).

읽기 전용 계정(ADMIN_BUSINESS_DB_URL, sentinel_biz_ro)으로 information_schema를 읽는다.
시스템 스키마와 뷰는 뺀다. 설정이 없거나 서버의 DB 이름과 맞지 않으면 호출하지 않는다 (routes에서 503).
"""
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

TABLES_SQL = text(
    "SELECT table_schema, table_name FROM information_schema.tables "
    "WHERE table_type = 'BASE TABLE' AND table_schema NOT IN ('pg_catalog', 'information_schema') "
    "ORDER BY table_schema, table_name"
)


def business_database_name(url: str) -> str | None:
    return make_url(url).database


@lru_cache
def _engine(url: str):
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=0,
                         connect_args={'connect_timeout': 3}, hide_parameters=True)


def list_tables(url: str) -> list[dict]:
    """[{'schema': 'public', 'table': 'employees'}, ...]"""
    with _engine(url).connect() as conn:
        rows = conn.execute(TABLES_SQL).all()
    return [{'schema': schema, 'table': table} for schema, table in rows]
