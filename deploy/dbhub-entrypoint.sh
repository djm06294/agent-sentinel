#!/bin/sh
# DBHub 설정(TOML)을 환경 변수로 만든 뒤 DBHub를 띄운다 (docs/BUSINESS_DB_ACCESS.md, 명세 PR B-2).
# 연결 2개를 한 DBHub에 둔다. 게이트가 쿼리 종류에 따라 골라 보낸다.
#   biz_ro: 읽기 전용 계정, readonly = true   → 도구 이름 execute_sql_biz_ro
#   biz_rw: 읽기·쓰기 계정,  readonly = false  → 도구 이름 execute_sql_biz_rw
#   search_objects는 읽기 연결에만 켠다 → 도구 이름 search_objects_biz_ro
# 비밀번호는 URL 인코딩해서 넣는다. 설정 파일에 비밀번호가 있으므로 본인만 읽을 수 있게 만든다.
set -eu

: "${BUSINESS_RO_USER:?}" "${BUSINESS_RO_PASSWORD:?}" "${BUSINESS_RW_USER:?}" "${BUSINESS_RW_PASSWORD:?}" "${BUSINESS_POSTGRES_DB:?}"

enc() { node -e 'process.stdout.write(encodeURIComponent(process.argv[1]))' "$1"; }
DB="$(enc "$BUSINESS_POSTGRES_DB")"
RO_DSN="postgres://$(enc "$BUSINESS_RO_USER"):$(enc "$BUSINESS_RO_PASSWORD")@business-db:5432/${DB}?sslmode=disable"
RW_DSN="postgres://$(enc "$BUSINESS_RW_USER"):$(enc "$BUSINESS_RW_PASSWORD")@business-db:5432/${DB}?sslmode=disable"

CONFIG=/tmp/dbhub.toml
umask 077
cat > "$CONFIG" <<TOML
[[sources]]
id = "biz_ro"
dsn = "$RO_DSN"

[[sources]]
id = "biz_rw"
dsn = "$RW_DSN"

[[tools]]
name = "execute_sql"
source = "biz_ro"
readonly = true

[[tools]]
name = "execute_sql"
source = "biz_rw"
readonly = false

[[tools]]
name = "search_objects"
source = "biz_ro"
TOML

# DBHUB_AUTH_TOKEN과 DBHUB_ALLOWED_HOSTS는 DBHub가 환경 변수로 직접 읽는다
exec dbhub --transport http --port 8080 --config "$CONFIG"
