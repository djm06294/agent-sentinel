# 이상탐지 명세 v1 (필수 범위)

Agent Sentinel은 에이전트의 DB 접근을 두 계층으로 감시한다.

| 계층 | 하는 일 | 구현 |
|---|---|---|
| 1계층 접근 통제 | 정책으로 호출마다 허용·차단한다 | Gateway PolicyGate + Admin API 정책 확인 (구현됨) |
| 2계층 이상탐지 | 정책상 허용돼 DB에 접근한 뒤의 행동 중 평소와 다른 수상한 행동을 찾아 관리자에게 알린다 | 이 문서 |

이 문서는 2계층의 필수 기능만 다룬다. 관리자 백엔드 작업 목록의 B-09(탐지), B-10(알림)에 해당한다.

원칙:

- 차단된 호출(`status = denied`)은 보지 않는다. 1계층이 이미 막았고 DB에 닿지 않았다.
- 모든 주체에 같은 기준을 쓰지 않고, 주체마다 **자기 평소 행동**과 비교한다.
- 판단은 두 방식 중 하나로 한다. `AI_ENABLED=true`면 **AI가 평소 행동과 비교해 판단**하고(12절), 아니면 기준값으로 판단한다(4절).
- 탐지하고 알리기만 한다. 판정과 조치는 관리자가 한다.

## 1. 범위

### 만드는 것

| # | 기능 | 위치 |
|---|---|---|
| 1 | 탐지기: 30초마다 새 로그를 읽어 주체별 평소 행동과 비교 | `app/detector/`, Compose `log-detector` |
| 2 | 탐지 결과 저장 | `sentinel_logs.anomaly_alerts` |
| 3 | 알림 API: 목록, 상세(근거 로그), 관리자 판정 | Log API(:8000) `/api/v1/alerts` |
| 4 | 콘솔 "이상 알림" 화면: 목록, 근거 보기, 정상·이상 판정 | `admin-frontend/` `/alerts` |

### 만들지 않는 것

| 항목 | 이유 |
|---|---|
| 허용·차단 판단, 차단 반복 알림 | 1계층 담당이다. |
| 기준값 탐지에 행 수·SQL 종류 추가 | Gateway가 이제 보내지만(2절), 기준값 탐지(4절)는 그대로 둔다. AI 판단(12절)이 이 값을 쓴다. |
| SQL 원문 분석 | 원문을 수집하지 않는 것이 설계 원칙이다. Gateway가 안에서 분석해 종류·테이블 이름·행 수만 남긴다. |
| 머신러닝 모델 학습 | 모델을 학습시키지 않는다. AI 판단은 이미 있는 LLM에 평소 행동과 이번 행동을 함께 보여 주고 묻는 방식이다(12절). |
| 자동 차단, 정책 자동 변경 | 오탐 하나로 업무가 멈출 수 있다. 차단이 필요하면 관리자가 1계층에서 한다(8절). |
| 외부 알림(메일·Slack·웹훅) | 콘솔 목록으로 충분하다. |
| 탐지 항목 추가(응답 시간, 세션 길이, 도구 비율 등) | 필수 3개를 실사용 로그로 검증한 뒤 추가한다. |
| 설정 화면 | 기준값은 환경변수로 바꾼다(10절). |
| 전체 로그 조회(B-07), 통계·대시보드(B-08) | 별도 작업이다. |
| 인증(T-03) | 다른 API와 함께 인증 작업 때 붙인다. |

## 2. 탐지에 쓰는 데이터

Gateway가 실제로 보내는 값 기준이다([GATEWAY_PIPELINE](GATEWAY_PIPELINE.md)).

| 필드 | 실제 값 | 탐지에 사용 |
|---|---|---|
| `user_id`, `agent_id` | 콘솔에 등록한 ID | O: 누가 |
| `timestamp` | Gateway가 요청을 받은 시각 | O: 언제 |
| `status` | `success` / `failure` / `denied` | O: `success`·`failure`만 본다 |
| `error_code` | 실패 사유 코드 | O: 실패를 셀 때 일부 제외 |
| `session_id`, `sequence_no` | Gateway 실행 1회, 받은 순서 | 근거 표시에만 |
| `tool_name` | `execute_sql` / `search_objects` / `unknown_tool` | 근거 표시에만 |
| `duration_ms` | 응답까지 걸린 시간 | 근거 표시에만 |
| `action` | SQL 종류(`read`·`delete`·`ddl` 등), `search`, 예전 로그는 `tool_call` | AI 판단만 ([GATEWAY_LOG_SPEC](GATEWAY_LOG_SPEC.md)) |
| `metadata` | 받은 행 수, 바뀐 행 수, 테이블 이름·수, 요청 크기. 예전 로그에는 없다 | AI 판단만. 테이블 이름은 AI에 보내지 않는다 |
| `resource` | 항상 `mcp:dbhub` | X: 고정값 |

기준값 탐지(4절)는 허용된 호출이 **언제, 얼마나 자주, 얼마나 실패했는지**로 판단한다.
AI 판단(12절)은 여기에 **어떤 종류의 SQL로 몇 행을 가져가거나 바꿨는지, 평소 쓰지 않던 테이블인지**를 더해 본다.

## 3. 평소 행동 (기준선)

### 단위

- 주체: `(user_id, agent_id)` 쌍. 다른 주체의 로그는 합치지 않는다.
- 구간: 10분 고정 구간. `window_start = floor(epoch(timestamp) / 600) * 600`. 한국 시각으로도 매시 00·10·20…분에 나뉜다.
- 활동 구간: 허용된 호출이 1건 이상 있는 구간.
- 시각: `timestamp`(발생 시각) 기준. Gateway 대기열이 늦게 보낸 로그도 발생 시각의 구간에 들어간다.
- 날짜와 시간대(몇 시)는 `DETECT_TIMEZONE`(기본 `Asia/Seoul`) 기준으로 나눈다.

### 구간마다 세는 값

| 값 | 세는 로그 |
|---|---|
| 호출 수 | `status`가 `success` 또는 `failure` |
| 실패 수 | `status = failure`. 단 `MCP_RESPONSE_TIMEOUT`, `MCP_SESSION_ENDED`는 뺀다. Gateway가 응답을 못 받은 것일 뿐 실제 실행 결과를 모른다. |

### 기준선 계산

- 기준 기간: 검사하는 구간이 속한 날(현지 날짜)의 **직전 14일**. 그날 로그는 기준선에 넣지 않는다.
- 기준선 값: 그 주체의 기준 기간 활동 구간들로 계산한다.
  - 호출 수의 평균·표준편차
  - 실패 수의 평균·표준편차
  - 시간대(0–23시)별로 활동한 날 수
  - 표준편차는 모표준편차(`stddev_pop`)를 쓴다.
- 관리자 판정 반영:
  - 미판정(`open`)이거나 이상(`suspicious`)으로 판정된 알림의 구간 로그는 기준선에서 뺀다. 이상 행동이 "평소"로 학습되지 않게 하기 위해서다.
  - 정상(`normal`)으로 판정된 알림의 구간은 넣는다. 관리자가 정상이라고 한 새 행동은 평소로 학습된다.
- 충분 조건: 활동 구간 30개 이상, 활동한 날 3일 이상. 모자라면 "기준선 없음"으로 본다(4절).
- 기준선은 따로 저장하지 않고 탐지할 때 계산한다. 한 주기 안에서는 (주체, 날짜)마다 한 번만 계산한다. 알림에는 그때의 기준선 값을 함께 저장해 근거로 남긴다.

## 4. 탐지 항목

| rule_id | 이름 | 단위 | 알림 조건 (기준선 있음) | 기준선 없음 | 의심되는 상황 |
|---|---|---|---|---|---|
| `CALL_SPIKE` | 호출 급증 | 10분 구간 | 호출 수 ≥ max(⌈평균 + 3×표준편차⌉, 20) | 호출 수 ≥ 60 | 평소보다 훨씬 많이 조회한다. 폭주 루프나 대량 추출 |
| `FAILURE_SPIKE` | 실패 급증 | 10분 구간 | 실패 수 ≥ max(⌈평균 + 3×표준편차⌉, 5) | 실패 수 ≥ 10 | 평소보다 SQL이 훨씬 많이 실패한다. 모르는 스키마를 더듬거나 오류 루프 |
| `UNUSUAL_HOUR` | 평소와 다른 시간대 | 1시간 (현지 시각) | 기준 기간에 그 시간대에 활동한 날이 0일이고, 이번 그 시간에 호출 3건 이상 | 검사하지 않음 | 평소 쓰지 않던 시간에 쓴다. 계정·에이전트 도용이나 무인 실행 |

예: 평소 10분에 평균 8건(표준편차 4) 호출하는 주체는 기준이 max(8 + 12, 20) = 20건이다. 어느 10분에 47건을 호출하면 알림이 난다.

- 최소값(20건, 5건): 평소 값이 작거나 일정하면 표준편차가 0에 가까워 조금만 늘어도 알림이 난다. 이를 막는 바닥값이다.
- 기준선 없음일 때의 고정값(60건, 10건): 새 주체라도 극단적인 경우는 잡는다. 평소 시간대는 알 수 없으므로 `UNUSUAL_HOUR`는 검사하지 않는다.
- 같은 항목·주체·구간(또는 시간)에는 알림이 1건만 있다. 이후 같은 구간의 로그는 건수만 갱신한다.
- 숫자는 모두 가안이다. 실사용 로그로 정한다(9절).

### 알려진 한계

- 고정 구간이라 경계에 걸친 몰림은 나뉘어 세어진다. 대신 같은 로그를 여러 번 처리해도 결과가 같고, 늦게 온 로그도 정확한 구간에 들어간다.
- 업무가 바뀌어 행동이 달라지면 관리자가 정상으로 판정할 때까지 알림이 난다.
- 며칠에 걸쳐 조금씩 늘리면 기준선도 따라 올라가 놓칠 수 있다.
- 주체별 기록이 쌓이기 전(3일, 활동 구간 30개)에는 고정값만 쓴다.

## 5. 탐지기

- 실행: Compose 서비스 `log-detector`. `log-api`와 같은 이미지를 쓰고 명령만 `python -m app.detector`로 바꾼다. 같은 `sentinel_logs`에 접속한다.
- 권한: `behavior_logs`는 읽기만 한다. 쓰는 테이블은 `anomaly_alerts`, `detector_state`뿐이다.
- 주기: `DETECTOR_INTERVAL_SECONDS`(기본 30초). 로그가 저장된 뒤 한 주기 안에 알림이 생긴다.
- `--once`: 한 주기만 돌고 종료한다. 테스트와 수동 실행용. 종료 코드는 0 정상, 1 DB 오류, 2 설정 오류.
- 동시 실행 방지: 주기마다 PostgreSQL advisory lock을 잡는다. 다른 탐지기가 처리 중이면 그 주기는 건너뛴다.
- 시간대 변환은 PostgreSQL의 `AT TIME ZONE`으로 한다. Windows의 Python에는 시간대 데이터가 없어 별도 패키지가 필요하기 때문이다.

한 주기 = 한 트랜잭션:

1. `detector_state`에서 체크포인트(`last_received_at`)를 읽는다. 없으면 처음부터(전체 로그) 처리한다.
2. 처리 대상: `received_at > 체크포인트 − 60초` 이고 `received_at ≤ DB now()`이며 `status`가 `success`·`failure`인 로그.
   60초 겹침은 체크포인트 직전에 시작해 늦게 커밋된 저장 트랜잭션을 놓치지 않기 위한 여유다(Log API의 `statement_timeout`은 5초).
3. 처리 대상 로그가 속한 (주체, 10분 구간)과 (주체, 1시간)을 고르고, 시간순으로 처리한다. 값은 새 로그만이 아니라 구간 전체를 다시 센다.
4. 이미 알림이 있는 구간은 기준과 상관없이 `event_count`, `first_event_at`, `last_event_at`, `updated_at`만 갱신하고
   `threshold`, `baseline`, `status`는 그대로 둔다. 로그는 지워지지 않으므로 건수는 줄지 않는다.
   알림이 없는 구간은 그 주체의 기준선을 계산해 4절의 조건과 비교하고, 넘으면 `anomaly_alerts`에 넣는다.
5. 체크포인트를 2의 상한값으로 저장하고 커밋한다.

성질:

- 같은 로그와 같은 판정 상태에서는 몇 번 처리해도 알림 수와 내용이 같다.
- 처음 켜면 전체 로그를 날짜순으로 처리하고, 구간마다 그날 기준의 직전 14일로 평가한다. 실사용 로그를 다 모은 뒤 켜도, 그사이 관리자 판정이 없었다면 계속 켜 둔 것과 같은 결과가 나온다.
- 관리자 판정은 이후 기준선 계산부터 반영된다. 이미 만든 알림은 기준선이 바뀌어도 지우지 않는다.
- 탐지기가 멈췄다 다시 켜지면 체크포인트부터 밀린 로그를 이어 처리한다.
- DB 오류가 나면 그 주기를 롤백하고 오류를 기록한 뒤 다음 주기에 다시 시도한다. 프로세스는 종료하지 않는다.
- 설정값이 잘못되면(정수 아님, 범위 밖, 없는 시간대) 시작할 때 오류로 종료한다.

## 6. 데이터 모델

`sentinel_logs`에 마이그레이션 `0002`로 추가한다. 기존 `behavior_logs` 컬럼은 바꾸지 않는다.

### anomaly_alerts

| 필드 | 타입 | 설명 |
|---|---|---|
| alert_id | UUID PK | 서버 생성 |
| rule_id | VARCHAR(64) | `CALL_SPIKE` / `FAILURE_SPIKE` / `UNUSUAL_HOUR` |
| user_id | VARCHAR(128) | 주체 |
| agent_id | VARCHAR(128) | 주체 |
| window_start | TIMESTAMPTZ | 구간 시작 (UTC로 저장) |
| window_end | TIMESTAMPTZ | 구간 끝. 10분 또는 1시간 뒤 |
| event_count | INTEGER | 이번 구간에서 센 값. 늦게 온 로그가 있으면 늘어난다. |
| threshold | INTEGER | 알림을 만들 때 적용한 기준 |
| baseline | JSONB | 알림을 만들 때의 기준선 값 (아래 예시) |
| first_event_at | TIMESTAMPTZ | 센 로그 중 가장 이른 timestamp |
| last_event_at | TIMESTAMPTZ | 센 로그 중 가장 늦은 timestamp |
| status | VARCHAR(16) | `open`(미판정, 기본) / `normal`(정상) / `suspicious`(이상) |
| reviewed_at | TIMESTAMPTZ null | 관리자가 판정한 시각 |
| created_at | TIMESTAMPTZ | DB now() |
| updated_at | TIMESTAMPTZ | DB now(), 갱신 시 변경 |

`baseline` 예시:

```json
// CALL_SPIKE·FAILURE_SPIKE, 기준선 있음
{"type": "subject", "period_start": "2026-11-17", "period_end": "2026-11-30",
 "active_windows": 86, "active_days": 9, "mean": 8.0, "std": 4.0}
// 기준선 없음 (고정값 적용)
{"type": "fixed", "period_start": "2026-11-17", "period_end": "2026-11-30",
 "active_windows": 12, "active_days": 2}
// UNUSUAL_HOUR
{"type": "subject", "period_start": "2026-11-17", "period_end": "2026-11-30",
 "active_windows": 86, "active_days": 9, "hour": 3, "hour_active_days": 0}
```

- UNIQUE `(rule_id, user_id, agent_id, window_start)`: 중복 알림 방지, UPSERT 기준.
- CHECK `rule_id`, `status` 허용값. CHECK `event_count >= threshold AND threshold >= 1`.
- CHECK `window_start <= first_event_at <= last_event_at < window_end`: 센 로그가 구간 안에 있어야 한다(`window_end > window_start`도 여기서 따라 나온다).
- CHECK `(status <> 'open') = (reviewed_at IS NOT NULL)`. CHECK `jsonb_typeof(baseline) = 'object'`.
- INDEX `(window_start, alert_id)`: 목록 정렬. INDEX `(status, window_start)`: 미판정 목록.
- INDEX `(user_id, agent_id, status)`: 기준선에서 뺄 구간 조회.

### detector_state

| 필드 | 타입 | 설명 |
|---|---|---|
| name | VARCHAR(64) PK | 항상 `default` |
| last_received_at | TIMESTAMPTZ | 마지막으로 처리한 `received_at` 상한 |
| updated_at | TIMESTAMPTZ | DB now() |

### behavior_logs 변경

- INDEX `(received_at)` 추가: 탐지기가 새 로그를 고를 때 쓴다. 기준선 계산은 기존 `(agent_id, timestamp)` 인덱스를 쓴다.

## 7. 알림 API

Log API(:8000)에 추가한다. 응답은 기존과 같이 `{"data": ...}`, 오류는 [API_SPEC](API_SPEC.md)의 형식과 코드를 따른다.
알림을 만들거나 지우는 API는 없다. 알림은 탐지기만 만든다.

| 메서드/경로 | 성공 | 기능 |
|---|---|---|
| GET /api/v1/alerts | 200 | 목록 |
| GET /api/v1/alerts/{alert_id} | 200 / 404 | 상세와 근거 로그 |
| PATCH /api/v1/alerts/{alert_id} | 200 / 404 / 422 | 관리자 판정 |

### GET /api/v1/alerts

쿼리: `status`(`open`/`normal`/`suspicious`, 생략하면 전체), `rule_id`, `user_id`, `agent_id`, `limit`(1–200, 기본 50), `offset`(0 이상, 기본 0).
정렬: `window_start` 내림차순, 같으면 `alert_id`.

```json
{
  "data": [
    {
      "alert_id": "3f0e…", "rule_id": "CALL_SPIKE",
      "user_id": "local-user", "agent_id": "dbhub-agent",
      "window_start": "2026-12-01T05:10:00Z", "window_end": "2026-12-01T05:20:00Z",
      "event_count": 47, "threshold": 20,
      "baseline": {"type": "subject", "period_start": "2026-11-17", "period_end": "2026-11-30",
                   "active_windows": 86, "active_days": 9, "mean": 8.0, "std": 4.0},
      "first_event_at": "2026-12-01T05:10:04.120Z", "last_event_at": "2026-12-01T05:18:52.881Z",
      "status": "open", "reviewed_at": null,
      "created_at": "2026-12-01T05:13:31Z", "updated_at": "2026-12-01T05:19:01Z"
    }
  ],
  "meta": {"total": 1, "limit": 50, "offset": 0}
}
```

### GET /api/v1/alerts/{alert_id}

목록 항목에 `events`를 더한다. `events`는 이 알림의 조건(주체, 구간, 세는 로그)으로 `behavior_logs`를 다시 조회한 결과다.
`timestamp`, `sequence_no` 순으로 최대 100건. 필드는 `log_id`, `timestamp`, `session_id`, `sequence_no`, `tool_name`, `status`, `error_code`, `duration_ms`.

```json
{
  "data": {
    "alert_id": "3f0e…", "rule_id": "CALL_SPIKE", "…": "목록 항목과 같음",
    "events": [
      {"log_id": "bdf2…", "timestamp": "2026-12-01T05:10:04.120Z", "session_id": "5b0c…e1",
       "sequence_no": 4, "tool_name": "execute_sql", "status": "success",
       "error_code": null, "duration_ms": 38}
    ]
  }
}
```

### PATCH /api/v1/alerts/{alert_id}

본문: `{"status": "normal"}`, `{"status": "suspicious"}`, `{"status": "open"}`(판정 취소) 중 하나. 다른 키나 값은 422.

| 값 | 의미 | 기준선 |
|---|---|---|
| `normal` | 정상 행동이었다 | 이 구간을 평소 행동에 넣는다 |
| `suspicious` | 이상 행동이 맞다 | 계속 뺀다 |
| `open` | 판정 취소 | 뺀다 |

`normal`·`suspicious`면 `reviewed_at = now()`, `open`이면 `null`. 이미 같은 상태면 그대로 200. 응답은 목록 항목 1건.
인증이 없으므로 누가 판정했는지는 남기지 않는다. T-03 이후 `reviewed_by`를 추가한다.

## 8. 관리자 콘솔: 이상 알림 화면

- Vite 프록시에 `/api/v1` → `LOG_API_URL`(기본 `http://127.0.0.1:8000`)을 `/api`보다 앞에 추가한다. Admin API에는 `/api/v1` 경로가 없어 겹치지 않는다.
- 사이드바 "이상 알림"의 "준비 중" 표시를 없앤다.
- 목록 표: 탐지 구간(현지 시각), 항목, 사용자, 에이전트, 근거 한 줄, 상태, 판정 버튼(정상 / 이상).
- 필터: 상태. 기본은 미판정(`open`).
- 행을 누르면 상세 다이얼로그: 근거 한 줄과 근거 로그 표.
- 판정은 PATCH 후 목록을 다시 불러온다. 목록은 30초마다 다시 불러온다(탐지 주기와 같음).

항목 이름과 근거 문구:

| rule_id | 이름 | 근거 문구 예 |
|---|---|---|
| `CALL_SPIKE` | 호출 급증 | 10분 동안 호출 47건. 평소 평균 8건, 기준 20건 |
| `FAILURE_SPIKE` | 실패 급증 | 10분 동안 실패 12건. 평소 평균 0.4건, 기준 5건 |
| `UNUSUAL_HOUR` | 평소와 다른 시간대 | 03시에 호출 5건. 지난 14일 동안 이 시간대 사용 기록 없음 |

기준선 없음(`baseline.type = fixed`)이면 "기록 부족으로 고정 기준 60건 적용"처럼 표시한다.

대응: 이상이면 "이상"으로 판정하고, 막아야 하면 기존 사용자·에이전트 화면에서 비활성화한다. 그러면 1계층이 `USER_INACTIVE`·`AGENT_INACTIVE`로 차단한다.
정상이면 "정상"으로 판정한다. 그 행동은 다음 날부터 평소 행동에 들어간다.

## 9. 실사용 로그 (기준선 데이터)

기준선과 기준값은 팀이 만드는 실사용 로그로 정한다. 수집할 때 지킬 것:

| 항목 | 내용 |
|---|---|
| 사람마다 다른 ID | Gateway의 `GATEWAY_USER_ID`를 사람별로 다르게 설정하고, 콘솔에도 같은 ID로 등록한다. 기본값(`local-user`)을 같이 쓰면 한 사람으로 합쳐진다. `agent_id`는 에이전트 종류(`claude_code` 등)라 Gateway가 자동으로 정한다. |
| 정책 먼저 등록 | 정책 확인을 켰다면 사용자·에이전트·대상 서버·ALLOW 정책을 먼저 등록한다. 안 하면 모두 차단되어 2계층이 볼 로그가 남지 않는다. |
| 정상 사용만 | 평소 업무처럼만 쓴다. 시연용 이상 행동은 별도 ID(예: `demo-user`)로 만든다. 섞이면 이상 행동이 평소로 학습된다. |
| 기간과 시간대 | 주체마다 3일 이상, 활동 10분 구간 30개(합계 약 5시간 사용) 이상. 평소 쓰는 시간대가 드러나도록 여러 날 비슷한 시간에 쓴다. |
| 사용 기록 | 누가 언제 어떤 작업을 했는지 간단히 적어 둔다. 알림이 정상인지 판정할 근거가 된다. |

기준값 조정: 수집한 로그에 탐지기를 돌려 알림 수를 본다. 정상 사용에서 주체당 하루 알림 1건 이하(가안)가 되도록 배수(3), 최소값(20, 5), 고정값(60, 10)을 조정하고, 결과를 아래 표에 남긴다.

```powershell
docker compose exec log-detector python tools/detection_report.py [--since YYYY-MM-DD] [--until YYYY-MM-DD]
```

리포트(읽기 전용)는 주체별 10분 구간당 호출·실패 분포(평균, 표준편차, p95, 최대)와 활동 시간대, 지금 설정으로 계산한 기준,
주체·날짜별 알림 수와 판정 상태를 보여준다. 탐지기는 처음 켤 때 쌓인 로그를 날짜순으로 평가하므로, 로그를 다 모은 뒤 켜도 된다.
기준값을 바꾼 뒤 다시 평가하려면 그 기간의 알림과 체크포인트를 지워야 하므로, 운영 DB가 아닌 복사본에서 한다.

기준값 조정 기록:

| 날짜 | 기간·주체 수 | 설정 (배수 / 호출 최소·고정 / 실패 최소·고정 / 시간대 최소) | 주체당 하루 최대 알림 | 조정 내용과 이유 |
|---|---|---|---|---|

## 10. 설정

탐지기 환경변수(`log-detector`):

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `DETECTOR_INTERVAL_SECONDS` | 30 | 탐지 주기 |
| `DETECT_TIMEZONE` | Asia/Seoul | 날짜·시간대 기준 |
| `DETECT_BASELINE_DAYS` | 14 | 기준 기간 |
| `DETECT_MIN_ACTIVE_WINDOWS` / `DETECT_MIN_ACTIVE_DAYS` | 30 / 3 | 기준선 충분 조건 |
| `DETECT_SIGMA` | 3 | 표준편차 배수 |
| `DETECT_CALL_FLOOR` / `DETECT_CALL_FIXED` | 20 / 60 | 호출 급증 최소값 / 기준선 없을 때 고정값 |
| `DETECT_FAILURE_FLOOR` / `DETECT_FAILURE_FIXED` | 5 / 10 | 실패 급증 최소값 / 기준선 없을 때 고정값 |
| `DETECT_HOUR_MIN_CALLS` | 3 | 평소와 다른 시간대 최소 호출 수 |

DB 접속은 `log-api`와 같은 `POSTGRES_*`, `DB_HOST`, `DB_PORT`를 쓴다. 콘솔은 `LOG_API_URL`(기본 `http://127.0.0.1:8000`)을 Vite 프록시 대상으로 쓴다.

## 11. 합의가 필요한 것

1. **콘솔이 알림을 Log API에서 직접 읽는 방식** (관리자 콘솔·백엔드 담당).
   알림이 로그와 같은 DB에 있으므로 Admin API가 `sentinel_logs`에 따로 접속할 필요가 없다. B-07·B-08도 같은 방식을 쓸지 함께 정한다.
2. **Gateway의 SQL 분석과 행 수 전송** (Gateway 담당). 구현해 두었다([GATEWAY_LOG_SPEC](GATEWAY_LOG_SPEC.md)). SQL을 Gateway 안에서 분석하는 것과 테이블 이름 저장은 합의가 필요하다.
3. **실사용 로그 수집 계획**: 누가, 며칠 동안, 어떤 ID로.
4. **AI 판단을 켤지** (팀 전체). 호출 기록 요약이 외부(Claude API)로 나가고 요금이 든다(12절).

## 12. AI 판단

정해 둔 규칙이나 기준값을 쓰지 않는다. 주체의 평소 행동과 이번 10분의 행동을 AI(Claude)에게 함께 보여 주고, **평소와 다르다고 판단하면** 알림(`AI_UNUSUAL`)을 만든다.
켜져 있는 동안 4절의 기준값 탐지는 돌지 않는다. 끄면 기준값 탐지로 돌아간다.

### 켜는 방법

`.env`에 `AI_ENABLED=true`와 `ANTHROPIC_API_KEY`를 넣고 `docker compose up -d --build`를 실행한다. 키는 커밋하지 않는다.

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `AI_ENABLED` | false | AI 판단 사용 |
| `AI_MODEL` | claude-opus-5-5 | 판단 모델 |
| `AI_MIN_CALLS` | 5 | 이보다 호출이 적은 구간은 묻지 않는다 |
| `AI_DAILY_LIMIT` | 200 | 최근 24시간 동안 판단할 최대 구간 수. 요금 상한 역할을 한다 |

### 한 주기

1. 최근 48시간의 10분 구간 중 끝난 지 1분이 지났고, 아직 판단하지 않았고, 허용된 호출이 5건 이상인 것을 오래된 순으로 최대 5개 고른다.
2. 평소 행동을 알 만큼 기록(3절 충분 조건)이 없는 주체는 비교할 수 없으므로 판단하지 않는다.
3. 구간마다 AI에 묻고 결과를 `ai_judgments`에 남긴다. 평소와 같다는 결과도 남겨 같은 구간을 다시 묻지 않는다.
4. 평소와 다르면 `anomaly_alerts`에 알림을 만든다. `baseline`에 제목·이유·다른 점·확인 우선순위·모델 이름이 들어간다.

### AI에 보내는 것

| 보냄 | 보내지 않음 |
|---|---|
| 평소 요약: 호출·실패 평균과 표준편차, 도구 비율, 응답 시간, 호출 간격, 시간대별 활동일 | 사용자·에이전트·세션 ID |
| 평소 SQL 요약: SQL 분석이 있는 기록의 비율, 종류별 호출 수와 쓴 날 수, 호출당·구간당 받은/바꾼 행 수(중앙값·p95·최대), 쓴 테이블 수, 요청 크기 | 테이블 이름 (평소 이름과 비교해 새 테이블 수만 보냄) |
| 앞 1시간과 이번 구간의 같은 요약, 요일과 시각. SQL 분석이 있으면 종류별 호출 수, 받은/바꾼 행 수(합계·최대), 쓴 테이블 수, 평소 쓰지 않던 테이블 수, 최대 요청 크기 | 날짜, SQL, 인수, 조회 결과 (원래 로그에 없음) |
| 호출 기록: 구간 시작부터 지난 초, 도구, SQL 종류, 결과, 오류 코드, 응답 시간, 받은/바꾼 행 수, 테이블 수, 새 테이블 수, 요청 크기 (최대 100건, 넘으면 앞뒤 50건) | 정해진 목록 밖의 도구·오류·종류 이름 (`unknown_tool`, `OTHER_ERROR`로 바꾸거나 뺌) |

- 새 테이블은 평소 기간(직전 14일)의 로그에 이름이 한 번도 없던 테이블이다. 이름을 모르는 테이블(`other`)은 세지 않는다.
- 평소 기간에 SQL 분석이 있는 기록이 하나도 없으면(예전 Gateway 로그뿐) 평소 SQL 요약과 새 테이블 수를 보내지 않는다.
- 판단 기준은 정해 주지 않는다. 평소 하지 않던 종류, 훨씬 많은 행, 새 테이블을 단서로 보되 평소에도 하던 일이면 평소 행동으로 보라고만 알려 준다(`app/detector/ai_judge.py`).

### 실패했을 때

| 상황 | 처리 |
|---|---|
| 네트워크·요금 한도·서버 오류 | 그 주기를 멈추고 다음 주기에 다시 묻는다 |
| 키·모델·결제 오류 | 오류를 기록하고 10분 뒤 다시 시도한다 |
| AI가 답변 거절 | 다른 모델로 한 번 넘긴다(`fallbacks`). 그래도 거절하면 `declined`로 남기고 알림은 만들지 않는다 |
| 읽을 수 없는 답 | `invalid`로 남기고 알림은 만들지 않는다 |

### 한계

- AI의 판단은 틀릴 수 있고, 같은 입력에도 답이 달라질 수 있다. 관리자가 근거 로그를 보고 판정한다.
- 48시간 넘게 판단하지 못한 구간(탐지기 정지, 하루 한도 초과)은 건너뛴다. 판단한 뒤 늦게 도착한 로그는 다시 판단하지 않는다.
- 미판정 AI 알림의 구간도 기준선에서 빠진다(3절). 오탐을 판정하지 않고 쌓아 두면 평소 행동이 덜 반영된다.
- 평소 기간에 오늘은 들어가지 않는다. 오늘 처음 쓴 테이블은 오늘 내내 새 테이블로 센다.
- 함수·뷰 안에서 접근하는 테이블과 Gateway가 분석하지 못한 SQL(`unknown`)의 테이블은 보이지 않는다.
