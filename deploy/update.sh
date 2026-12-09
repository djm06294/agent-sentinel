#!/usr/bin/env bash
# 데모 서버를 main 최신 코드로 갱신한다.
# GitHub Actions(.github/workflows/deploy.yml)가 배포용 SSH 키로 접속하면 이 스크립트만 실행된다
# (authorized_keys의 command= 설정, deploy/README.md 7단계). 서버에서 직접 실행해도 된다.
set -euo pipefail

# git pull이 실행 중인 이 파일을 바꿀 수 있으므로, 함수로 감싸 전체를 먼저 읽고 실행한다
main() {
	cd "$(dirname "$(readlink -f "$0")")/.."

	git fetch --quiet origin main
	git checkout --quiet main
	git merge --ff-only --quiet origin/main
	echo "배포 커밋: $(git log -1 --format='%h %s')"

	local compose=(docker compose -f compose.yaml -f deploy/compose.deploy.yaml)

	# 순서가 중요하다: 스키마 변경(소유자) → 서비스 계정 권한 → 앱 기동.
	# 권한 스크립트는 테이블이 있어야 GRANT할 수 있고, 앱은 계정이 있어야 뜨기 때문이다 (PR F).

	# 1. 이미지 빌드
	"${compose[@]}" build

	# 2. DB를 먼저 올린다 (헬스체크 통과까지 기다린다)
	"${compose[@]}" up -d --wait --wait-timeout 600 control-db log-db business-db

	# 3. 스키마 변경: 소유자 계정으로 한 번씩 실행하고 끝난다 (실패하면 여기서 멈춘다)
	"${compose[@]}" run --rm admin-migrate
	"${compose[@]}" run --rm log-migrate

	# 4. 서비스 계정 (멱등). 데이터가 이미 있는 볼륨에도 배포 때마다 적용된다
	"${compose[@]}" exec -T control-db sh -c 'psql -v ON_ERROR_STOP=1 -v gate_password="$CONTROL_GATE_DB_PASSWORD" -v admin_password="$CONTROL_ADMIN_APP_DB_PASSWORD" -v dbname="$POSTGRES_DB" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < control-db/migrate/001_service_roles.sql
	"${compose[@]}" exec -T log-db sh -c 'psql -v ON_ERROR_STOP=1 -v log_api_password="$LOG_API_DB_PASSWORD" -v detector_password="$LOG_DETECTOR_DB_PASSWORD" -v dbname="$POSTGRES_DB" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < log-db/migrate/001_service_roles.sql
	# 업무 DB 쓰기 계정 (sentinel_biz_rw). 데이터가 이미 있는 볼륨에는 init이 다시 돌지 않으므로 배포 때마다 멱등하게 실행한다
	"${compose[@]}" exec -T business-db sh -c 'psql -v ON_ERROR_STOP=1 -v rw_password="$BUSINESS_RW_PASSWORD" -v dbname="$POSTGRES_DB" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < business-db/migrate/001_rw_role.sql

	# 5. 전체 기동. 모든 서비스가 running(헬스체크가 있으면 healthy)이 될 때까지 기다리고, 실패하면 0이 아닌 값으로 끝난다
	"${compose[@]}" up -d --wait --wait-timeout 600
	"${compose[@]}" ps

	# 이전 빌드에서 남은 이미지 정리 (디스크 공간 확보)
	docker image prune -f >/dev/null
	exit 0
}

main "$@"
