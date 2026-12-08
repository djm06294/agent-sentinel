#!/bin/sh
# 업무 DB 읽기 전용 계정. DBHub는 이 계정으로만 접속한다 (쓰기 권한 없음).
# 이 파일은 enterprise_db.sql보다 먼저 실행된다 (파일 이름 순서).
# ALTER DEFAULT PRIVILEGES 덕분에 뒤에 만드는 테이블도 자동으로 SELECT가 열린다.
set -e
: "${BUSINESS_RO_PASSWORD:?BUSINESS_RO_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
CREATE ROLE sentinel_biz_ro LOGIN PASSWORD '$BUSINESS_RO_PASSWORD';
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO sentinel_biz_ro;
GRANT USAGE ON SCHEMA public TO sentinel_biz_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO sentinel_biz_ro;
EOSQL
