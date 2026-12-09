-- 업무 DB 쓰기 계정 sentinel_biz_rw를 만들고 권한을 맞춘다 (명세 PR B, B-1).
-- 이미 데이터가 있는 데모 서버 볼륨에는 init 스크립트가 다시 돌지 않으므로, 배포할 때마다 실행해도 안전하게 만들었다.
-- 실행 계정: 테이블 소유자 (POSTGRES_USER = sentinel_biz). 실행 방법은 deploy/update.sh 참고.
-- psql 변수: rw_password(계정 비밀번호), dbname(DB 이름). 둘 다 컨테이너 환경 변수에서 받는다.

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sentinel_biz_rw') THEN
    CREATE ROLE sentinel_biz_rw LOGIN;
  END IF;
END
$$;

ALTER ROLE sentinel_biz_rw LOGIN PASSWORD :'rw_password';
GRANT CONNECT ON DATABASE :"dbname" TO sentinel_biz_rw;
GRANT USAGE ON SCHEMA public TO sentinel_biz_rw;
-- 기존 테이블·시퀀스 (TRUNCATE·REFERENCES·TRIGGER·스키마 CREATE는 주지 않는다)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO sentinel_biz_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sentinel_biz_rw;
-- 읽기 전용 계정도 기존 테이블을 조회할 수 있게 맞춘다 (init 이후 만든 테이블이 빠져 있을 때를 대비)
GRANT SELECT ON ALL TABLES IN SCHEMA public TO sentinel_biz_ro;
-- 앞으로 만들 테이블·시퀀스 (소유자가 만든 것에만 적용된다)
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sentinel_biz_rw;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO sentinel_biz_rw;
