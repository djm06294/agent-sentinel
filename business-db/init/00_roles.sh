#!/bin/sh
# 업무 DB 계정 두 개 (docs/BUSINESS_DB_ACCESS.md, 명세 PR B).
# - sentinel_biz_ro: 읽기 전용. DBHub의 biz_ro 연결이 쓴다. 쓰기 권한이 없다.
# - sentinel_biz_rw: 조회·입력·수정·삭제. DBHub의 biz_rw 연결이 쓴다. TRUNCATE·DDL 권한은 주지 않는다.
# 이 파일은 enterprise_db.sql보다 먼저 실행된다 (파일 이름 순서).
# ALTER DEFAULT PRIVILEGES 덕분에 뒤에 만드는 테이블도 자동으로 권한이 열린다.
# 이미 데이터가 있는 볼륨에는 이 파일이 다시 돌지 않는다 → business-db/migrate/001_rw_role.sql을 배포 때 실행한다.
set -e
: "${BUSINESS_RO_PASSWORD:?BUSINESS_RO_PASSWORD is required}"
: "${BUSINESS_RW_PASSWORD:?BUSINESS_RW_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
CREATE ROLE sentinel_biz_ro LOGIN PASSWORD '$BUSINESS_RO_PASSWORD';
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO sentinel_biz_ro;
GRANT USAGE ON SCHEMA public TO sentinel_biz_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO sentinel_biz_ro;

CREATE ROLE sentinel_biz_rw LOGIN PASSWORD '$BUSINESS_RW_PASSWORD';
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO sentinel_biz_rw;
GRANT USAGE ON SCHEMA public TO sentinel_biz_rw;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sentinel_biz_rw;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO sentinel_biz_rw;
EOSQL
