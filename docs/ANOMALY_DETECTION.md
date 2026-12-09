# 이상탐지 명세 v1 (필수 범위)

Agent Sentinel은 에이전트의 DB 접근을 두 계층으로 감시한다.

| 계층 | 하는 일 | 구현 |
|---|---|---|
| 1계층 접근 통제 | 정책으로 호출마다 허용·차단한다 | Gateway PolicyGate + Admin API 정책 확인 (구현됨) |
| 2계층 이상탐지 | 정책상 허용돼 DB에 접근한 뒤의 행동 중 평소와 다른 수상한 행동을 찾아 관리자에게 알린다 | 이 문서 |

이 문서는 2계층의 필수 기능만 다룬다. 관리자 백엔드 작업 목록의 B-09(탐지), B-10(알림)에 해당한다.

원칙:

- 차단된 호출(`status = denied`)은 보지 않는다. 1계층이 이미 막았고 DB에 닿지 않았다.
- 모든 주체에 같은 기준을 쓰지 않는다. 주체마다 **자기 평소 행동을 학습한 모델**과 비교해 평소에서 벗어난 구간을 찾는다(4절).
- 평소 기록이 모자란 새 주체는 모델을 만들 수 없으므로, 고정 기준으로 극단적인 경우만 잡는다(4절).
- 탐지하고 알리기만 한다. 판정과 조치는 관리자가 한다.

## 1. 범위

### 만드는 것

| # | 기능 | 위치 |
|---|---|---|
| 1 | 탐지기: 30초마다 끝난 10분 구간을 주체별 평소 행동 모델과 비교 | `app/detector/`, Compose `log-detector` |
| 2 | 탐지 결과 저장 | `sentinel_logs.anomaly_alerts`, `window_scores` |
| 3 | 알림 API: 목록, 상세(근거 로그), 관리자 판정 | Log API(:8000) `/api/v1/alerts` |
| 4 | 콘솔 "이상 알림" 화면: 목록, 근거 보기, 정상·이상 판정 | `admin-frontend/` `/alerts` |

### 만들지 않는 것

| 항목 | 이유 |
|---|---|
| 허용·차단 판단, 차단 반복 알림 | 1계층 담당이다. |
| 값마다 따로 정한 기준값 탐지(호출 급증, 실패 급증, 평소와 다른 시간대) | 처음에는 이 셋으로 탐지했지만, 학습 모델이 같은 값을 다른 값과 함께 보므로 모델 하나로 합쳤다. 그때 만들어진 알림은 그대로 조회·판정할 수 있다(4절). |
| SQL 원문 분석 | 원문을 수집하지 않는 것이 설계 원칙이다. Gateway가 안에서 분석해 종류·테이블 이름·행 수만 남긴다. |
| 외부 AI 서비스(LLM)에 판단 맡기기 | 호출 기록이 밖으로 나가고 요금이 들며, 같은 입력에도 답이 달라진다. 평소 행동 학습과 판단은 탐지기 안에서 한다. |
| 이상 사례로 학습(지도 학습) | 이상 사례와 정답 표시가 없다. 정상 기록만으로 학습하는 비지도 방식을 쓴다. |
| 자동 차단, 정책 자동 변경 | 오탐 하나로 업무가 멈출 수 있다. 차단이 필요하면 관리자가 1계층에서 한다(8절). |
| 외부 알림(메일·Slack·웹훅) | 콘솔 목록으로 충분하다. |
| 설정 화면 | 설정은 환경변수로 바꾼다(10절). |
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
| `tool_name` | `execute_sql` / `search_objects` / `unknown_tool` | O: 구조 검색 수 |
| `duration_ms` | 응답까지 걸린 시간 | O: 응답 시간 |
| `action` | SQL 종류(`read`·`delete`·`ddl` 등), `search`, 예전 로그는 `tool_call` | O: SQL 종류별 수 ([GATEWAY_LOG_SPEC](GATEWAY_LOG_SPEC.md)) |
| `metadata` | 받은 행 수, 바뀐 행 수, 테이블 이름·수, 요청 크기. 예전 로그에는 없다 | O: 행 수, 테이블 수, 요청 크기. 테이블 이름은 새 테이블을 세는 데만 쓰고 알림에 남기지 않는다 |
| `resource` | 항상 `mcp:dbhub` | X: 고정값 |

탐지기는 허용된 호출이 **언제, 얼마나 자주, 얼마나 실패했는지**를 보고, Gateway의 SQL 분석이 있으면
**어떤 종류의 SQL로 몇 행을 가져가거나 바꿨는지, 평소 쓰지 않던 테이블인지**를 더해 본다.

## 3. 평소 행동 (학습 데이터)

### 단위

- 주체: `(user_id, agent_id)` 쌍. 다른 주체의 로그는 합치지 않는다.
- 구간: 10분 고정 구간. `window_start = floor(epoch(timestamp) / 600) * 600`. 한국 시각으로도 매시 00·10·20…분에 나뉜다.
- 활동 구간: 허용된 호출이 1건 이상 있는 구간.
- 시각: `timestamp`(발생 시각) 기준. Gateway 대기열이 늦게 보낸 로그도 발생 시각의 구간에 들어간다.
- 날짜와 시간대(몇 시)는 `DETECT_TIMEZONE`(기본 `Asia/Seoul`) 기준으로 나눈다.

### 세는 로그

| 값 | 세는 로그 |
|---|---|
| 호출 수 | `status`가 `success` 또는 `failure` |
| 실패 수 | `status = failure`. 단 `MCP_RESPONSE_TIMEOUT`, `MCP_SESSION_ENDED`는 뺀다. Gateway가 응답을 못 받은 것일 뿐 실제 실행 결과를 모른다. |

구간마다 계산하는 나머지 값(특징)은 4절에 있다.

### 학습 범위

- 기준 기간: 검사하는 구간이 속한 날(현지 날짜)의 **직전 14일**. 그날 로그는 학습에 넣지 않는다.
- 학습 데이터: 그 주체의 기준 기간 활동 구간들.
- 관리자 판정 반영:
  - 미판정(`open`)이거나 이상(`suspicious`)으로 판정된 알림의 구간 로그는 뺀다. 이상 행동이 "평소"로 학습되지 않게 하기 위해서다.
  - 정상(`normal`)으로 판정된 알림의 구간은 넣는다. 관리자가 정상이라고 한 새 행동은 평소로 학습된다.
- 충분 조건: 활동 구간 30개 이상, 활동한 날 3일 이상. 모자라면 모델을 만들지 않고 고정 기준으로 본다(4절).
- 모델은 따로 저장하지 않고 탐지할 때 학습한다. 한 주기 안에서는 (주체, 날짜)마다 한 번만 학습한다. 알림에는 학습한 구간 수와 날 수를 함께 남긴다.

## 4. 판단

새 알림은 한 항목뿐이다.

| rule_id | 이름 | 단위 | 알림 조건 |
|---|---|---|---|
| `BEHAVIOR_ANOMALY` | 평소와 다른 행동 | 10분 구간 | 평소 기록이 충분하면: 학습 모델의 벗어남 점수 > 알림 기준. 모자라면: 호출 수 ≥ 60 또는 실패 수 ≥ 10 |

같은 주체·구간에는 알림이 1건만 있다. 이후 같은 구간의 로그는 건수만 갱신한다(5절). 숫자는 모두 가안이며 실사용 로그로 정한다(9절).

### 학습 모델

주체(사용자·에이전트)마다 **평소 10분 구간들을 학습한 모델**을 만들고, 새 구간이 평소에서 얼마나 벗어났는지 점수로 잰다.
외부 서비스 없이 탐지기 안에서 계산한다(scikit-learn, numpy). 정상 기록만으로 학습하는 비지도 방식이라 이상 사례나 정답 표시가 필요 없다.
점수 두 개를 함께 본다.

| 점수 | 잡는 것 | 계산 | 기준 |
|---|---|---|---|
| 고립 점수 | 값 하나하나는 평소 범위지만 조합이 드문 구간 | Isolation Forest(트리 200개, 트리당 평소 구간 최대 256개). 드문 구간일수록 적은 분할로 고립되어 점수(0~1)가 높다 | 평소 구간 고립 점수의 99% 분위수. 0.5보다 작게 두지 않는다 |
| 범위 밖 점수 | 평소보다 훨씬 큰 값, 평소 한 번도 없던 값(첫 DELETE, 권한 변경 등) | 특징마다 평소 최솟값~최댓값을 벗어난 만큼을 아래 눈금으로 재어 합친 길이 | 3 |

- 벗어남 점수 = max(고립 점수 ÷ 고립 기준, 범위 밖 점수 ÷ 범위 밖 기준). **1을 넘으면 알림**이다.
- 확인 우선순위: 벗어남 점수가 2 이상이면 높음, 1.5 이상이면 보통, 그 아래면 낮음.
- 범위 밖 점수를 따로 두는 이유: Isolation Forest는 평소 값의 범위 안에서만 나누므로, 범위를 크게 벗어난 값이나 평소 늘 0이던 값은
  고립 점수가 거의 오르지 않는다. 실험(평소 300구간)에서 Isolation Forest만으로는 첫 DELETE·대량 조회·호출 폭주·새벽 사용·첫 권한 변경을
  모두 놓쳤고, 범위 밖 점수를 더하면 새벽 사용을 뺀 4건을 잡았다.
- 같은 입력이면 같은 결과가 나오도록 난수를 고정한다. 학습은 주체·날짜마다 약 0.2초, 한 구간 판단은 수 ms다. 평소 기록이 늘어도
  트리당 표본 수가 정해져 있어 학습 시간과 메모리가 거의 늘지 않는다.
- 처음 만든 모델(k-최근접 이웃)은 평소 기록 수의 제곱으로 학습 시간·메모리가 늘어 교체했다(1만 구간에서 학습 1.8초·메모리 800MB).

구간 특징:

| 묶음 | 특징 | 쓰는 조건 |
|---|---|---|
| 기본 | 호출 수, 실패 수, 구조 검색 수, 응답 시간(중앙값), 시간대 | 항상 |
| SQL | 종류별 호출 수(조회·추가·수정·삭제·구조 변경·권한 변경·기타·분석 못 함), 받은 행(합계·한 번 최대), 바뀐 행(합계·한 번 최대), 쓴 테이블 수, 처음 쓴 테이블 수, 요청 크기(최대) | 이번 구간의 모든 호출과 평소 구간의 80% 이상에 Gateway SQL 분석이 있을 때 |

- 개수는 로그 눈금(log(1+x))으로, 시각은 24시간 원 위의 점으로 바꾼다. 23시와 0시가 가깝게 잡힌다.
- 특징마다 평소 값의 표준편차로 나눠 눈금을 맞춘다(범위 밖 점수와 "다른 점" 설명에 쓴다). 평소 늘 같던 값은 특징별 최소 단위로 나눈다.
  평소 한 번도 없던 SQL 종류(예: 첫 DELETE)는 한 번만 해도 범위 밖 기준을 넘도록 최소 단위를 작게(0.15) 둔다. 흔한 조회·분석 실패는 0.5.
- 처음 쓴 테이블 수: 평소 기간에 한 번도 나오지 않은 테이블 이름의 수. 학습할 때는 시간순으로 센다(기간 첫날 쓴 테이블은 아는 것으로 둔다).
  이름을 모르는 테이블(`other`)은 세지 않는다. 새 테이블 하나만으로는 알림이 나지 않고, 많은 행 조회 같은 다른 변화와 겹치면 난다.
- 실패와 구조 검색은 비율이 아니라 건수로 센다. 호출 2건 중 1건 실패가 50%로 커 보이지 않게 하기 위해서다.

이렇게 하면 처음의 기준값 탐지가 따로 보던 것도 함께 잡힌다. 평소보다 훨씬 많은 호출·실패는 호출 수·실패 수 특징의 범위 밖 점수로,
평소 쓰지 않던 시간대는 시간대 특징으로 벗어남 점수가 커진다(평소 시간대가 넓게 퍼진 주체는 약하다, 한계 참고).

### 평소 기록이 모자랄 때: 고정 기준

새 사용자·에이전트처럼 3절의 충분 조건(3일, 활동 구간 30개)에 못 미치면 모델을 만들 수 없다.
이때는 10분 구간의 **호출 수 ≥ 60** 또는 **실패 수 ≥ 10**이면 알림을 만든다. 폭주 루프나 오류 루프 같은 극단적인 경우만 잡는다.
평소를 모르므로 시간대·SQL 종류 같은 다른 값은 보지 않는다. 확인 우선순위는 이번 값이 고정 기준의 몇 배인지로 정한다(학습 모델과 같은 배수).

### 알림의 `baseline`

```json
// 학습 모델
{"type": "model", "period_start": "2026-11-17", "period_end": "2026-11-30",
 "active_windows": 86, "active_days": 9, "model": "iforest-v1", "features": "sql",
 "score": 6.06, "threshold": 1.0, "isolation": 0.52, "isolation_limit": 0.6, "outside": 18.18, "outside_limit": 3.0,
 "severity": "high",
 "title": "바뀐 행(합계)·바뀐 행(한 번 최대) 평소와 다름",
 "reason": "평소 86개 구간으로 학습한 모델과 비교한 벗어남 점수 6.1 (1을 넘으면 알림; 고립 점수 0.52/기준 0.60, 범위 밖 점수 18.2/기준 3).",
 "differences": [{"aspect": "바뀐 행(합계)", "usual": "0행", "current": "4,000행"},
                 {"aspect": "삭제(DELETE)", "usual": "0건", "current": "5건"}]}
// 평소 기록 부족 (고정 기준)
{"type": "fixed", "period_start": "2026-11-17", "period_end": "2026-11-30",
 "active_windows": 12, "active_days": 2, "severity": "high",
 "title": "호출 수가 고정 기준 이상",
 "reason": "평소 기록이 모자라(활동 구간 12개, 2일) 학습 모델 대신 고정 기준과 비교.",
 "differences": [{"aspect": "호출 수", "usual": "기준 60건", "current": "130건"}]}
```

- `score`는 벗어남 점수이고 `threshold`는 항상 1이다. 두 점수와 각 기준은 `isolation`, `outside`와 `*_limit`에 있다.
- 다른 점: 가장 비슷한 평소 구간과 비교해 가장 크게 다른 특징 최대 3개. 평소 값은 평소 구간 전체의 중앙값·최대로 보여 준다.
- 테이블 이름, SQL 원문, ID는 알림에 남기지 않는다. 알림의 `threshold` 컬럼은 1이고, 실제 기준은 `baseline`에 있다.

### 합치기 전 알림

처음의 기준값 탐지가 만든 `CALL_SPIKE`(호출 급증), `FAILURE_SPIKE`(실패 급증), `UNUSUAL_HOUR`(평소와 다른 시간대, 1시간 구간) 알림은
지우지 않는다. 목록·상세·판정은 그대로 되고, 정상·이상 판정은 학습 데이터에 반영된다(3절). 새로 만들지는 않는다.
이 알림의 `baseline`은 `{"type": "subject" | "fixed", ..., "mean", "std"}` 또는 `{"hour", "hour_active_days"}` 모양이다.

### 한계

- 평소 시간대가 넓게 퍼진 주체(예: 9~18시)의 새벽 사용은 시간대 값이 평소 범위를 조금만 벗어나 놓칠 수 있다. 시간대가 좁은 주체는 잡는다.
- 고립 기준은 평소 구간의 99% 분위수라, 정상 구간도 약 1%는 고립 점수가 기준을 넘는다. 실험(정상 2,000구간)에서 오탐은 약 2%였다(이전 모델은 0.2%).
- 평소에 없던 일을 찾을 뿐 위험한지는 모른다. 업무가 바뀌면 관리자가 정상으로 판정할 때까지 알림이 난다.
- 평소 기록이 모자란 주체는 고정 기준으로 호출·실패 수만 본다. 처음 며칠 동안의 대량 삭제·대량 조회는 잡지 못한다.
- 미판정 알림의 구간은 학습에서 빠진다. 오탐을 판정하지 않고 쌓아 두면 평소 행동이 덜 반영된다.
- 며칠에 걸쳐 조금씩 늘리면 모델도 따라 배워 놓칠 수 있다.
- 오늘은 학습 기간에 들어가지 않는다. 오늘 처음 쓴 테이블은 오늘 내내 새 테이블로 센다.
- 고정 구간이라 경계에 걸친 몰림은 나뉘어 세어진다. 구간 안의 순서(예: 구조 검색 직후 대량 조회)는 보지 않는다.
- 함수·뷰 안에서 접근하는 테이블과 Gateway가 분석하지 못한 SQL(`unknown`)의 테이블은 보이지 않는다.

## 5. 탐지기

- 실행: Compose 서비스 `log-detector`. `log-api`와 같은 이미지를 쓰고 명령만 `python -m app.detector`로 바꾼다. 같은 `sentinel_logs`에 접속한다.
- 권한: `behavior_logs`는 읽기만 한다. 쓰는 테이블은 `anomaly_alerts`, `window_scores`뿐이다.
- 주기: `DETECTOR_INTERVAL_SECONDS`(기본 30초). 구간이 끝나고 1분 뒤부터 한 주기 안에 알림이 생긴다.
- `--once`: 한 주기만 돌고 종료한다. 테스트와 수동 실행용. 종료 코드는 0 정상, 1 DB 오류, 2 설정 오류.
- 동시 실행 방지: 주기마다 PostgreSQL advisory lock을 잡는다. 다른 탐지기가 처리 중이면 그 주기는 건너뛴다.
- 시간대 변환은 PostgreSQL의 `AT TIME ZONE`으로 한다. Windows의 Python에는 시간대 데이터가 없어 별도 패키지가 필요하기 때문이다.

한 주기 = 한 트랜잭션:

1. 최근 48시간(`DETECT_LOOKBACK_HOURS`)의 10분 구간 중 끝난 지 1분이 지났고, 아직 재지 않았거나 잰 뒤 호출 수가 바뀐(늦게 온 로그) 구간을
   오래된 순으로 최대 200개 고른다. 값은 새 로그만이 아니라 구간 전체를 다시 센다.
2. 주체·날짜별로 평소 구간을 읽어 모델을 학습한다(3절). 기록이 모자라면 모델 없이 고정 기준으로 본다(4절).
3. 결과를 `window_scores`에 남긴다(`normal` / `anomalous` / `no_model`). 정상도 남겨 같은 구간을 다시 재지 않는다.
4. 이미 알림이 있는 구간은 판단과 상관없이 `event_count`, `first_event_at`, `last_event_at`, `updated_at`만 갱신하고
   `threshold`, `baseline`, `status`는 그대로 둔다. 로그는 지워지지 않으므로 건수는 줄지 않는다.
   알림이 없는 구간은 벗어났거나(모델) 고정 기준 이상이면 `anomaly_alerts`에 넣는다.

성질:

- 같은 로그와 같은 판정 상태에서는 몇 번 처리해도 알림 수와 내용이 같다.
- 밀린 구간은 오래된 순으로 잰다. 앞 날짜에 만든 알림(미판정) 구간은 뒤 날짜의 학습에서 빠진다.
- 관리자 판정은 이후 학습부터 반영된다. 이미 만든 알림은 학습 데이터가 바뀌어도 지우지 않는다.
- 탐지기가 48시간 넘게 멈췄다면 그보다 오래된 구간은 재지 않는다. 쌓아 둔 로그를 다시 잴 때만 `DETECT_LOOKBACK_HOURS`를 늘린다(9절).
- DB 오류가 나면 그 주기를 롤백하고 오류를 기록한 뒤 다음 주기에 다시 시도한다. 프로세스는 종료하지 않는다.
- 설정값이 잘못되면(정수 아님, 범위 밖, 없는 시간대) 시작할 때 오류로 종료한다.

## 6. 데이터 모델

`sentinel_logs`에 마이그레이션 `0002`(알림)와 `0003`(학습 모델)으로 추가한다. 기존 `behavior_logs` 컬럼은 바꾸지 않는다.

### anomaly_alerts

| 필드 | 타입 | 설명 |
|---|---|---|
| alert_id | UUID PK | 서버 생성 |
| rule_id | VARCHAR(64) | `BEHAVIOR_ANOMALY`. 합치기 전 알림은 `CALL_SPIKE` / `FAILURE_SPIKE` / `UNUSUAL_HOUR`(4절) |
| user_id | VARCHAR(128) | 주체 |
| agent_id | VARCHAR(128) | 주체 |
| window_start | TIMESTAMPTZ | 구간 시작 (UTC로 저장) |
| window_end | TIMESTAMPTZ | 구간 끝. 10분 뒤(합치기 전 `UNUSUAL_HOUR`는 1시간 뒤) |
| event_count | INTEGER | 이번 구간의 호출 수. 늦게 온 로그가 있으면 늘어난다. |
| threshold | INTEGER | `BEHAVIOR_ANOMALY`는 1. 합치기 전 알림은 적용한 기준값 |
| baseline | JSONB | 알림을 만들 때의 판단 근거 (4절) |
| first_event_at | TIMESTAMPTZ | 센 로그 중 가장 이른 timestamp |
| last_event_at | TIMESTAMPTZ | 센 로그 중 가장 늦은 timestamp |
| status | VARCHAR(16) | `open`(미판정, 기본) / `normal`(정상) / `suspicious`(이상) |
| reviewed_at | TIMESTAMPTZ null | 관리자가 판정한 시각 |
| created_at | TIMESTAMPTZ | DB now() |
| updated_at | TIMESTAMPTZ | DB now(), 갱신 시 변경 |

- UNIQUE `(rule_id, user_id, agent_id, window_start)`: 중복 알림 방지, UPSERT 기준.
- CHECK `rule_id`, `status` 허용값. CHECK `event_count >= threshold AND threshold >= 1`.
- CHECK `window_start <= first_event_at <= last_event_at < window_end`: 센 로그가 구간 안에 있어야 한다(`window_end > window_start`도 여기서 따라 나온다).
- CHECK `(status <> 'open') = (reviewed_at IS NOT NULL)`. CHECK `jsonb_typeof(baseline) = 'object'`.
- INDEX `(window_start, alert_id)`: 목록 정렬. INDEX `(status, window_start)`: 미판정 목록.
- INDEX `(user_id, agent_id, status)`: 학습 데이터에서 뺄 구간 조회.

### window_scores

탐지기가 잰 10분 구간. 구간마다 1건(UNIQUE `user_id, agent_id, window_start`)이다.
`call_count`(잰 때의 호출 수), `result`(`normal` / `anomalous` / `no_model`), `score`, `threshold`, `created_at`, `updated_at`.
`no_model`은 평소 기록이 모자라 모델 없이 고정 기준으로만 본 구간이다.
CHECK: `no_model`이면 `score`·`threshold`가 비어 있고, 아니면 둘 다 있다. `call_count >= 1`.

0003은 0002의 `detector_state`(체크포인트)와 `behavior_logs (received_at)` 인덱스를 지운다. 탐지기는 체크포인트 대신
`window_scores`로 잰 구간을 기억하고, 구간은 기존 `(timestamp, log_id)` 인덱스로 고른다.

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
      "alert_id": "3f0e…", "rule_id": "BEHAVIOR_ANOMALY",
      "user_id": "local-user", "agent_id": "dbhub-agent",
      "window_start": "2026-12-01T05:10:00Z", "window_end": "2026-12-01T05:20:00Z",
      "event_count": 47, "threshold": 1,
      "baseline": {"type": "model", "period_start": "2026-11-17", "period_end": "2026-11-30",
                   "active_windows": 86, "active_days": 9, "…": "4절"},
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
`BEHAVIOR_ANOMALY`는 구간의 허용된 호출 전체, 합치기 전 `FAILURE_SPIKE`는 센 실패만이다.
`timestamp`, `sequence_no` 순으로 최대 100건. 필드는 `log_id`, `timestamp`, `session_id`, `sequence_no`, `tool_name`, `status`, `error_code`, `duration_ms`.

```json
{
  "data": {
    "alert_id": "3f0e…", "rule_id": "BEHAVIOR_ANOMALY", "…": "목록 항목과 같음",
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

| 값 | 의미 | 학습 데이터 |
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
- 행을 누르면 상세 다이얼로그: 근거와 근거 로그 표.
- 판정은 PATCH 후 목록을 다시 불러온다. 목록은 30초마다 다시 불러온다(탐지 주기와 같음).

항목 이름과 근거 문구:

| 근거 | 이름 | 근거 문구 예 |
|---|---|---|
| 학습 모델 | 평소와 다른 행동 | 바뀐 행(합계)·삭제(DELETE) 평소와 다름 (아래 줄에 점수와 알림 기준) |
| 고정 기준 | 평소와 다른 행동 | 호출 수가 고정 기준 이상 (기록 부족) |

상세에는 다른 점(학습 모델은 "평소 → 이번", 고정 기준은 "기준 → 이번"), 확인 우선순위를 보여 주고,
학습 모델이면 벗어남 점수와 알림 기준, 모델 이름을 함께 보여 준다.
합치기 전 알림은 예전 문구 그대로 보여 준다(예: "10분 동안 호출 47건. 평소 평균 8건, 기준 20건").

대응: 이상이면 "이상"으로 판정하고, 막아야 하면 기존 사용자·에이전트 화면에서 비활성화한다. 그러면 1계층이 `USER_INACTIVE`·`AGENT_INACTIVE`로 차단한다.
정상이면 "정상"으로 판정한다. 그 행동은 다음 날부터 평소 행동에 들어간다.

## 9. 실사용 로그 (학습 데이터)

모델이 배울 평소 행동과 알림 기준은 팀이 만드는 실사용 로그로 정한다. 수집할 때 지킬 것:

| 항목 | 내용 |
|---|---|
| 사람마다 다른 ID | Gateway의 `GATEWAY_USER_ID`를 사람별로 다르게 설정하고, 콘솔에도 같은 ID로 등록한다. 기본값(`local-user`)을 같이 쓰면 한 사람으로 합쳐진다. `agent_id`는 에이전트 종류(`claude_code` 등)라 Gateway가 자동으로 정한다. |
| 정책 먼저 등록 | 정책 확인을 켰다면 사용자·에이전트·대상 서버·READ_ONLY 이상 정책을 먼저 등록한다. 안 하면 모두 차단되어 2계층이 볼 로그가 남지 않는다. |
| 정상 사용만 | 평소 업무처럼만 쓴다. 시연용 이상 행동은 별도 ID(예: `demo-user`)로 만든다. 섞이면 이상 행동이 평소로 학습된다. |
| 기간과 시간대 | 주체마다 3일 이상, 활동 10분 구간 30개(합계 약 5시간 사용) 이상. 평소 쓰는 시간대가 드러나도록 여러 날 비슷한 시간에 쓴다. |
| 사용 기록 | 누가 언제 어떤 작업을 했는지 간단히 적어 둔다. 알림이 정상인지 판정할 근거가 된다. |

설정 조정: 수집한 로그에 탐지기를 돌려 알림 수를 본다. 정상 사용에서 주체당 하루 알림 1건 이하(가안)가 되도록
알림 기준(`MODEL_QUANTILE`, `MODEL_OUTSIDE_LIMIT`), 특징별 최소 단위(`app/detector/features.py`), 고정 기준(60, 10)을 조정하고, 결과를 아래 표에 남긴다.

```powershell
docker compose exec log-detector python tools/detection_report.py [--since YYYY-MM-DD] [--until YYYY-MM-DD]
```

리포트(읽기 전용)는 주체별 10분 구간당 호출·실패 분포(평균, 표준편차, p95, 최대)와 활동 시간대,
탐지기가 잰 구간의 결과별 수와 벗어남 점수 분포(중앙값, p95, 최대)·알림 기준, 주체·날짜별 알림 수와 판정 상태를 보여준다.
탐지기는 최근 48시간의 구간만 재므로, 로그를 다 모은 뒤 처음부터 다시 재려면 운영 DB가 아닌 복사본에서 그 기간의
`BEHAVIOR_ANOMALY` 알림과 `window_scores`를 지우고 `DETECT_LOOKBACK_HOURS`를 그 기간이 들어가게 늘려 돌린다. 밀린 구간은 오래된 순으로 잰다.

설정 조정 기록:

| 날짜 | 기간·주체 수 | 설정 (분위수 / 최소 점수 / 고정 기준 호출·실패) | 주체당 하루 최대 알림 | 조정 내용과 이유 |
|---|---|---|---|---|

## 10. 설정

탐지기 환경변수(`log-detector`):

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `DETECTOR_INTERVAL_SECONDS` | 30 | 탐지 주기 |
| `DETECT_TIMEZONE` | Asia/Seoul | 날짜·시간대 기준 |
| `DETECT_LOOKBACK_HOURS` | 48 | 이보다 오래된 구간은 재지 않는다 |
| `DETECT_BASELINE_DAYS` | 14 | 학습 기간 (직전 며칠) |
| `DETECT_MIN_ACTIVE_WINDOWS` / `DETECT_MIN_ACTIVE_DAYS` | 30 / 3 | 모델을 만들 충분 조건 |
| `MODEL_TREES` | 200 | Isolation Forest 트리 수 |
| `MODEL_SAMPLES` | 256 | 트리 하나가 학습할 평소 구간 수 (기록이 적으면 전부) |
| `MODEL_QUANTILE` | 0.99 | 평소 구간 고립 점수 중 이 분위수를 고립 기준으로 (0.5보다 작게 두지 않음) |
| `MODEL_OUTSIDE_LIMIT` | 3 | 범위 밖 점수 기준. 넘으면 알림 |
| `DETECT_CALL_FIXED` / `DETECT_FAILURE_FIXED` | 60 / 10 | 평소 기록이 모자랄 때 10분 구간 호출 수 / 실패 수 고정 기준 |

DB 접속은 `log-api`와 같은 `POSTGRES_*`, `DB_HOST`, `DB_PORT`를 쓴다. 콘솔은 `LOG_API_URL`(기본 `http://127.0.0.1:8000`)을 Vite 프록시 대상으로 쓴다.

## 11. 합의가 필요한 것

1. **콘솔이 알림을 Log API에서 직접 읽는 방식** (관리자 콘솔·백엔드 담당).
   알림이 로그와 같은 DB에 있으므로 Admin API가 `sentinel_logs`에 따로 접속할 필요가 없다. B-07·B-08도 같은 방식을 쓸지 함께 정한다.
2. **Gateway의 SQL 분석과 행 수 전송** (Gateway 담당). 구현해 두었다([GATEWAY_LOG_SPEC](GATEWAY_LOG_SPEC.md)). SQL을 Gateway 안에서 분석하는 것과 테이블 이름 저장은 합의가 필요하다.
3. **실사용 로그 수집 계획**: 누가, 며칠 동안, 어떤 ID로.
4. **탐지 숫자** (가안): 트리 200개·표본 256개, 고립 분위수 0.99, 범위 밖 기준 3, 특징별 최소 단위, 고정 기준 60·10. 실사용 로그로 오탐을 보고 정한다(9절).
