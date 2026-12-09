"""컨테이너 진입점: uvicorn access_gate.main:app

필요한 환경변수 (deploy/compose.deploy.yaml 참고)
- CONTROL_DATABASE_URL: control_db 접속 주소 (SQLAlchemy 형식)
- DBHUB_AUTH_TOKEN: DBHub 호출에 붙이는 게이트 전용 토큰
- DBHUB_URL: 기본 http://dbhub:8080/mcp
- GATE_DATABASE: 게이트가 보호하는 DB 이름 (기본 enterprise_db)
- LOG_API_URL: 행동 로그를 넘길 로그 API 주소 (기본 http://log-api:8000/api/v1/logs)
"""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from access_gate.app import create_app


def build_app():
    engine = create_engine(os.environ['CONTROL_DATABASE_URL'], pool_pre_ping=True, pool_size=5, max_overflow=5)
    return create_app(
        sessionmaker(bind=engine, expire_on_commit=False),
        dbhub_url=os.environ.get('DBHUB_URL', 'http://dbhub:8080/mcp'),
        dbhub_token=os.environ['DBHUB_AUTH_TOKEN'],
        database=os.environ.get('GATE_DATABASE', 'enterprise_db'),
        log_api_url=os.environ.get('LOG_API_URL', 'http://log-api:8000/api/v1/logs'),
    )


app = build_app()
