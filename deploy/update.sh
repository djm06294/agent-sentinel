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

	# 모든 서비스가 running(헬스체크가 있으면 healthy)이 될 때까지 기다리고, 실패하면 0이 아닌 값으로 끝난다
	docker compose -f compose.yaml -f deploy/compose.deploy.yaml up -d --build --wait --wait-timeout 600
	docker compose -f compose.yaml -f deploy/compose.deploy.yaml ps

	# 업무 DB 쓰기 계정 (sentinel_biz_rw). 데이터가 이미 있는 볼륨에는 init이 다시 돌지 않으므로 배포 때마다 멱등하게 실행한다
	docker compose -f compose.yaml -f deploy/compose.deploy.yaml exec -T business-db sh -c 'psql -v ON_ERROR_STOP=1 -v rw_password="$BUSINESS_RW_PASSWORD" -v dbname="$POSTGRES_DB" -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < business-db/migrate/001_rw_role.sql

	# 이전 빌드에서 남은 이미지 정리 (디스크 공간 확보)
	docker image prune -f >/dev/null
	exit 0
}

main "$@"
