-- 로그 DB(sentinel_logs) 서비스 계정 (명세 PR F, F-3)
-- 실행 계정: 소유자 (POSTGRES_USER = sentinel). 반드시 log-migrate(alembic) 뒤에 실행한다: 테이블이 있어야 권한을 줄 수 있다.
-- 배포할 때마다 실행해도 안전하다 (멱등).
-- psql 변수: log_api_password, detector_password, dbname (deploy/update.sh가 컨테이너 환경 변수에서 넘긴다)

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sentinel_log_api') THEN
    CREATE ROLE sentinel_log_api LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sentinel_detector') THEN
    CREATE ROLE sentinel_detector LOGIN;
  END IF;
END
$$;

ALTER ROLE sentinel_log_api LOGIN PASSWORD :'log_api_password';
ALTER ROLE sentinel_detector LOGIN PASSWORD :'detector_password';
GRANT CONNECT ON DATABASE :"dbname" TO sentinel_log_api, sentinel_detector;
GRANT USAGE ON SCHEMA public TO sentinel_log_api, sentinel_detector;

-- log-api: 행동 로그 저장과 조회, 알림 조회와 판정 (판정 컬럼만 바꾼다). 알림을 새로 만들지는 않는다
GRANT SELECT, INSERT ON behavior_logs TO sentinel_log_api;
GRANT SELECT ON anomaly_alerts TO sentinel_log_api;
GRANT UPDATE (status, reviewed_at, updated_at) ON anomaly_alerts TO sentinel_log_api;

-- 탐지기: 행동 로그 읽기, 알림과 점수 쓰기. 행동 로그는 쓰지 않는다
GRANT SELECT ON behavior_logs TO sentinel_detector;
GRANT SELECT, INSERT, UPDATE ON anomaly_alerts, window_scores TO sentinel_detector;
