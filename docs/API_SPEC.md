# API 명세 v1

Base URL: `http://localhost:8000`. JSON 본문, Content-Type `application/json`.

| 메서드/경로 | 성공 | 기능 |
|---|---|---|
| POST /api/v1/logs | 201 | 검증 후 커밋된 로그 반환. 데모 서버에서는 관리자 웹 경로(Caddy)로 보내면 403이다. 로그는 `/gate/logs`(사용자 토큰)로만 받는다 (PR F-4) |
| GET /api/v1/logs | 200 | 로그 목록 (아래 "로그 목록") |
| GET /api/v1/logs/{log_id} | 200 | UUID 단건 조회 |
| GET /api/v1/stats | 200 | 대시보드 통계 (아래 "대시보드 통계") |
| GET /api/v1/alerts | 200 | 이상탐지 알림 목록 (아래 "이상탐지 알림") |
| GET /api/v1/alerts/{alert_id} | 200 | 알림 상세와 근거 로그 |
| PATCH /api/v1/alerts/{alert_id} | 200 | 관리자 판정 (open / normal / suspicious) |
| GET /health | 200 | 프로세스 생존 |
| GET /ready | 200 / 503 | DB 연결 및 behavior_logs 접근 확인 |

## 저장 예시

```json
{
  "timestamp": "2026-11-19T09:00:00+09:00",
  "user_id": "user-demo", "agent_id": "agent-demo", "session_id": "session-demo",
  "request_id": "00000000-0000-0000-0000-000000000001", "sequence_no": 0,
  "tool_name": "db.query", "action": "read", "resource": "table:orders",
  "status": "success", "duration_ms": 12,
  "metadata": {"result_count": 3, "transport": "http", "resource_type": "table"}
}
```

응답 예시(실제 log_id와 received_at은 서버가 생성):

```json
{
  "data": {
    "log_id": "bdf2b315-1b42-4992-8b93-1b84fbedcba6",
    "timestamp": "2026-11-19T00:00:00Z", "received_at": "2026-11-19T00:00:01Z",
    "user_id": "user-demo", "agent_id": "agent-demo", "session_id": "session-demo",
    "request_id": "00000000-0000-0000-0000-000000000001", "sequence_no": 0,
    "tool_name": "db.query", "action": "read", "resource": "table:orders",
    "status": "success", "duration_ms": 12, "error_code": null,
    "metadata": {"result_count": 3, "rows_affected": null, "retry_count": null,
                 "transport": "http", "resource_type": "table",
                 "request_bytes": null, "tables": null, "table_count": null}
  }
}
```

GET 응답 구조도 동일하다. 응답 metadata의 미지정 필드는 null로 표현되며 DB에서는 생략된다.
상태 응답은 `{"data":{"status":"ok"}}` / `{"data":{"status":"ready"}}`.

## 오류

공통 형식: `{"error":{"code":"validation_error","message":"Invalid request; see /docs for the schema"}}`.

| 상태 | code | 의미 |
|---|---|---|
| 404 | not_found | 존재하지 않는 UUID 또는 경로 |
| 409 | duplicate_log | 같은 agent/session/sequence_no 재전송 |
| 413 | payload_too_large | 본문 16KB 초과 |
| 422 | validation_error | 필수값/타입/시간대/enum/metadata/JSON 오류 |
| 500 | internal_error | 예상하지 못한 서버 오류 |
| 503 | database_unavailable / database_error | 접속 실패, 저장·조회 오류 |

입력 원문, SQL, 연결 문자열, DB 예외는 오류 응답에 포함하지 않는다.
`denied`/`failure` 로그를 정상 수신하면 201이다. 기록된 행동의 결과와 수집 API 결과는 별개다.
이 서비스는 접근 권한을 판정하지 않는다.

행동 로그에 대한 인증·배치·수정·삭제 API는 제공하지 않는다. 503 직후 실제 커밋 여부가 불명확할 수 있으므로
생산자는 같은 순번을 유지해서 재전송하고 409를 별도 처리해야 한다.
스키마의 실행 가능한 명세는 `/openapi.json`과 `/docs`를 사용한다.

## 로그 목록

관리자 콘솔의 행동 로그 화면(F-07)이 쓴다.

| 요청 | 설명 |
|---|---|
| `GET /api/v1/logs?user_id=&agent_id=&session_id=&tool_name=&status=&from=&to=&limit=50&offset=0` | 모든 조건은 선택. `status`는 `success`·`failure`·`denied`. `from` 이상 `to` 미만이고 둘 다 시간대가 있는 ISO 8601. `limit` 1–200, `offset` 0 이상. `timestamp` 내림차순. 응답 `{"data": [...], "meta": {"total", "limit", "offset"}}`, 항목은 단건 조회와 같은 모양 |

잘못된 `status`·식별자·`limit`, 시간대 없는 `from`·`to`는 422 `validation_error`다.
이 API도 아직 인증이 없다(T-03). 127.0.0.1(배포 서버에서는 웹 서버의 아이디·비밀번호 뒤)에만 노출한다.

## 대시보드 통계

관리자 콘솔의 대시보드 화면(F-02)이 쓴다. 날짜는 한국 시각(`Asia/Seoul`)으로 나눈다.

| 요청 | 설명 |
|---|---|
| `GET /api/v1/stats?days=14` | `days` 1–90, 오늘을 포함한 최근 며칠. 응답 `{"data": {...}}` |

| 필드 | 뜻 |
|---|---|
| `timezone`, `days` | 날짜를 나눈 시간대, 기간 |
| `daily[]` | 날짜별 `success`·`failure`·`denied`·`total`. 오래된 날부터, 기록이 없는 날도 0으로 들어간다 |
| `today` | `daily`의 마지막 항목(오늘)과 같다 |
| `top_users[]`, `top_agents[]` | 기간 동안 호출이 많은 순 최대 5개. `id`, `total`, `failure`, `denied` |
| `open_alerts` | 판정하지 않은(`open`) 알림 수. 기간과 상관없다 |
| `alerts_today` | 오늘 만들어진 알림 수 |

잘못된 `days`는 422 `validation_error`다. 이 API도 아직 인증이 없다(T-03).

## 이상탐지 알림

2계층 이상탐지기(`log-detector`)가 만든 알림을 조회하고 관리자가 판정한다. 알림을 만들거나 지우는 API는 없다.
필드와 판정의 의미는 [ANOMALY_DETECTION 7절](ANOMALY_DETECTION.md#7-알림-api)을 따른다.

| 요청 | 설명 |
|---|---|
| `GET /api/v1/alerts?status=&rule_id=&user_id=&agent_id=&limit=50&offset=0` | 모든 조건은 선택. `limit` 1–200, `offset` 0 이상. `window_start` 내림차순. 응답 `{"data": [...], "meta": {"total", "limit", "offset"}}` |
| `GET /api/v1/alerts/{alert_id}` | 목록 항목 + `events`(규칙이 센 로그, 시간순 최대 100건). 없으면 404 |
| `PATCH /api/v1/alerts/{alert_id}` | 본문 `{"status": "normal" \| "suspicious" \| "open"}`만 허용. `normal`·`suspicious`면 `reviewed_at` 설정, `open`이면 null. 없으면 404 |

잘못된 `status`·`rule_id`·식별자·`limit`, PATCH의 다른 키는 422 `validation_error`다.
이 API도 아직 인증이 없다(T-03). 127.0.0.1에만 노출한다.
