-- 권한 DB(control_db) 서비스 계정 (명세 PR F, F-1·F-2)
-- 실행 계정: 소유자 (POSTGRES_USER = sentinel_admin). 반드시 admin-migrate(alembic) 뒤에 실행한다: 테이블이 있어야 권한을 줄 수 있다.
-- 배포할 때마다 실행해도 안전하다 (멱등).
-- 런타임 계정은 DML만 가진다. 구조 변경(마이그레이션)은 소유자 계정이 한다.
-- psql 변수: gate_password, admin_password, dbname (deploy/update.sh가 컨테이너 환경 변수에서 넘긴다)

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sentinel_gate') THEN
    CREATE ROLE sentinel_gate LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sentinel_admin_app') THEN
    CREATE ROLE sentinel_admin_app LOGIN;
  END IF;
END
$$;

ALTER ROLE sentinel_gate LOGIN PASSWORD :'gate_password';
ALTER ROLE sentinel_admin_app LOGIN PASSWORD :'admin_password';
GRANT CONNECT ON DATABASE :"dbname" TO sentinel_gate, sentinel_admin_app;
GRANT USAGE ON SCHEMA public TO sentinel_gate, sentinel_admin_app;

-- 접근 게이트: 사용자 확인과 정책 판정에 필요한 읽기 (정책·사용자는 게이트가 바꾸지 않는다)
GRANT SELECT ON agent, target_server, access_policy, agent_user, enrollment_code TO sentinel_gate;
-- 접근 게이트: 등록 때 토큰을 저장하는 컬럼, 등록 코드를 쓴 표시. 다른 컬럼은 바꿀 수 없다
GRANT UPDATE (token_hash, token_expires_at, updated_at) ON agent_user TO sentinel_gate;
GRANT UPDATE (used_at) ON enrollment_code TO sentinel_gate;

-- 관리자 앱(런타임): 테이블 읽기·쓰기만. 구조 변경과 권한 변경은 소유자 계정만 한다
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sentinel_admin_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sentinel_admin_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sentinel_admin_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO sentinel_admin_app;
