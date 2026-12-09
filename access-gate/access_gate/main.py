"""컨테이너 진입점: uvicorn access_gate.main:app

필요한 환경변수 (deploy/compose.deploy.yaml 참고)
- CONTROL_DATABASE_URL: control_db 접속 주소 (SQLAlchemy 형식)
- DBHUB_AUTH_TOKEN: DBHub 호출에 붙이는 게이트 전용 토큰
- DBHUB_URL: 기본 http://dbhub:8080/mcp
- GATE_DATABASE: 게이트가 보호하는 DB 이름 (기본 enterprise_db)
- LOG_API_URL: 행동 로그를 넘길 로그 API 주소 (기본 http://log-api:8000/api/v1/logs)
- GATE_DEFAULT_SCHEMA: 스키마 없이 쓴 테이블의 스키마 (기본 public)
- GATE_MAX_BODY_BYTES: MCP 요청 본문 최대 크기 (기본 262144)
- ADMIN_POLICY_ALLOW_DDL: true면 DDL 판정을 켠다 (기본 false. 정책 엔진 설정과 같다)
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
        default_schema=os.environ.get('GATE_DEFAULT_SCHEMA', 'public'),
        max_body_bytes=int(os.environ.get('GATE_MAX_BODY_BYTES', 256 * 1024)),
    )


app = build_app()
