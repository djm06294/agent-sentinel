# 개발·테스트 가이드

## 로컬 Python 환경

Python 3.11+가 필요하다.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

DB만 Docker로 띄우고 로그 API를 호스트에서 실행할 때 (Compose의 log-api가 8000을 쓰고 있으면 함께 띄우지 않는다):

```powershell
docker compose -f compose.yaml -f compose.local.yaml up -d log-db
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

## pytest

```powershell
.venv\Scripts\python.exe -m pytest -m "not integration" -q     # 단위 테스트, DB 불필요
docker compose exec log-api python tools/run_integration.py      # PostgreSQL 통합 테스트
```

통합 테스트는 개발 DB 이름에 `_test`를 붙인 별도 DB를 만들어 쓰고, 테스트마다 롤백한다. 개발 데이터는 건드리지 않는다.
log-api 이미지가 현재 코드보다 오래됐으면 다시 빌드하거나, 현재 코드를 마운트한 일회성 컨테이너로 실행한다.

```powershell
docker compose run --rm --no-deps -v "${PWD}:/service" log-api python tools/run_integration.py
```

다른 테스트 DB를 쓰려면 `TEST_DATABASE_URL`(이름이 `_test`로 끝나는 별도 DB)을 지정하고 `pytest -m integration`을 실행한다.

| 파일 | 내용 | DB |
|---|---|---|
| tests/test_unit.py | 로그 API 입력 검증·오류 응답 | 불필요 |
| tests/test_integration.py | 로그 저장·조회, 순번, 중복 409 | PostgreSQL |
| tests/test_detector_unit.py | 탐지기 설정 검증, 평소 기록이 모자랄 때의 고정 기준 | 불필요 |
| tests/test_alerts_api.py | 알림 API 입력 검증 + 목록·상세·판정 | 일부 PostgreSQL |
| tests/test_logs_api.py | 로그 목록 API 입력 검증 + 필터·기간·페이지 | 일부 PostgreSQL |
| tests/test_stats_api.py | 통계 API 입력 검증 + 날짜별 집계·상위 사용자·알림 수 | 일부 PostgreSQL |
| tests/test_model.py | 학습 모델(Isolation Forest + 범위 밖 점수): 정상·첫 DELETE·시간대·대량 조회 판단, 고립 기준, 같은 입력 같은 결과, 우선순위, 설명, 구간 특징 | 불필요 |
| tests/test_detector.py | 탐지 주기: 학습 모델 판단, 기록 부족 시 고정 기준, 학습 기간·제외 구간, 새 테이블, 늦은 로그 재측정·판정 유지, 잴 구간, 밀린 구간 순서, 동시 실행 | PostgreSQL |
| tests/test_schema.py | 0002·0003 마이그레이션, 모델 일치, 제약 조건 | PostgreSQL |
| tests/test_detection_report.py | 탐지 설정 조정 리포트 | PostgreSQL |

## 수동 확인 도구

아래 도구는 개발 로그 DB에 합성 로그를 남기며 지우지 않는다.

| 도구 | 하는 일 |
|---|---|
| `postman/Agent-Sentinel.postman_collection.json` | `base_url`을 `http://localhost:8000`으로 두고 Collection Runner로 전체 실행. 저장 201, 조회 200, 잘못된 요청 422 |
| `.venv\Scripts\python.exe tools/smoke_test.py` | 로그 1건 저장·조회, 같은 요청 재전송 409 |
| `.venv\Scripts\python.exe tools/verify_gateway_pipeline.py` | 실제 Gateway → 로그 API → PostgreSQL ([GATEWAY_PIPELINE](GATEWAY_PIPELINE.md)) |
| `.venv\Scripts\python.exe tools/simulate_anomalies.py` | 탐지기가 켜진 상태에서 `demo-user`로 평소 기록 7일치와 이상 행동 3가지(약 650건, SQL 분석 값 포함)를 보내고 알림을 기다림. BEHAVIOR_ANOMALY 3건 |
| `docker compose exec log-detector python tools/detection_report.py` | 탐지 설정 조정 리포트, 읽기 전용 ([ANOMALY_DETECTION](ANOMALY_DETECTION.md) 9절) |

`examples/`의 JSON 6개는 단위 테스트와 수동 확인에 쓰는 합성 로그다. `06_sequence.json`은 배열이라 항목별로 POST한다.

## 문제 점검

- 503: `docker compose ps`, `docker compose logs --tail 100 log-api log-db`로 DB 상태와 마이그레이션 적용을 확인한다.
- 422: 시간대가 있는 timestamp, 숫자 타입, 허용 metadata, status와 error_code 조합을 확인한다.
- 409: 같은 agent_id·session_id·sequence_no를 다시 보냈다.
- 비밀번호를 바꾼 뒤 접속 실패: 기존 volume의 계정 비밀번호는 `.env`만 바꿔서는 바뀌지 않는다.
