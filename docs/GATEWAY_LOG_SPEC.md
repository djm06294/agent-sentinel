# Gateway 행동 로그 확장 명세 (초안)

팀 합의 전이다. 로그 API(`app/schemas/log.py`)와 학습 모델([ANOMALY_DETECTION](ANOMALY_DETECTION.md) 12절)은 이 명세를 반영했다.
Gateway 구현(`sql-summary.ts`, `behavior-logger.ts`)은 따로 반영한다. 전송 규칙은 [GATEWAY_PIPELINE](GATEWAY_PIPELINE.md)을 따른다.

## 1. 목적과 범위

지금 로그는 언제·얼마나·성공했는지만 담아, 이상탐지가 **무엇을 얼마나** 했는지 볼 수 없다. 네 가지를 추가한다.

| 추가 | 필드 | 값을 얻는 곳 |
|---|---|---|
| SQL 종류 | `action` (기존 필드) | 요청의 `sql` 분석 |
| 테이블 | `metadata.tables`, `metadata.table_count` (새 필드) | 요청의 `sql` 분석 |
| 행 수 | `metadata.result_count`, `metadata.rows_affected` (API가 이미 받는 필드) | DBHub 응답 |
| 요청 크기 | `metadata.request_bytes` (새 필드) | 요청의 `arguments` |

넣지 않는 것: SQL 원문, 조건 값, 조회 결과, 오류 메시지, 컬럼, 쿼리 해시, 응답 크기, 대상 DB, 역할.
이 명세는 로그를 남기는 데까지다. 학습 모델이 쓰는 방법은 ANOMALY_DETECTION 12절에 있고, 정책 판정(Q1)에 쓰는 것은 따로 정한다.

## 2. 필드

### action

| 값 | SQL |
|---|---|
| `read` | SELECT, VALUES, SHOW, EXPLAIN(실행하지 않는 것), COPY TO STDOUT |
| `insert` | INSERT, COPY FROM |
| `update` | UPDATE |
| `delete` | DELETE, TRUNCATE |
| `ddl` | CREATE, ALTER, DROP, SELECT INTO |
| `privilege` | GRANT, REVOKE, 역할 변경, SET ROLE, ALTER … OWNER TO |
| `other` | 트랜잭션·설정, CALL, DO, VACUUM, 서버 파일·프로그램으로의 COPY TO 등 그 밖의 분석된 문장 |
| `unknown` | 분석하지 못함 |
| `search` | 도구가 `search_objects` |
| `tool_call` | 그 밖의 도구 (지금과 같음) |

- 한 요청에 여러 문장이 있거나 CTE 안에 쓰기가 있으면 가장 위험한 값 하나를 쓴다.
  순서: `privilege` > `ddl` > `delete` > `update` > `insert` > `other` > `read`. 한 문장이라도 분석하지 못하면 요청 전체가 `unknown`이다.
- `EXPLAIN ANALYZE`는 실제로 실행하므로 안쪽 문장으로 분류한다. `PREPARE … AS` 안의 문장도 같다.
- MERGE는 WHEN 절의 동작(INSERT·UPDATE·DELETE) 중 가장 위험한 것으로 분류한다.
- 함수 안에서 하는 일은 보이지 않는다. 다만 `set_config`는 SET과 같아 SET처럼 분류한다(`'role'`이면 `privilege`).
- `resource`는 `mcp:dbhub` 그대로 둔다. 테이블이 여러 개일 수 있어 한 값으로 담을 수 없다.

### metadata

| 키 | 타입 | 규칙 |
|---|---|---|
| `request_bytes` | 정수 0..2^31-1 | `JSON.stringify(params.arguments ?? {})`의 UTF-8 바이트 수. 모든 도구에 남긴다 |
| `tables` | 문자열 배열, 최대 10개 | 중복을 뺀 이름. 스키마를 썼으면 `schema.table`. 이름 합계 600바이트까지만 담는다 |
| `table_count` | 정수 0..1000 | 중복을 뺀 전체 테이블 수. `tables`에 다 담지 못해도 전체 수를 남긴다 |
| `result_count` | 정수 (기존) | 에이전트가 받은 행 수. 응답의 `statements[].rows` 길이의 합 |
| `rows_affected` | 정수 (기존) | 변경된 행 수. 쓰기 문장의 `statements[].count` 합 |

- 값을 모르면 0이 아니라 **키를 생략**한다. 실패·차단된 호출에는 행 수가 없다.
- `tables`는 `execute_sql`을 분석했을 때만 남긴다. 테이블이 없는 SQL은 빈 배열과 `table_count: 0`이다.
- CTE 이름은 테이블이 아니므로 뺀다. 뷰는 뷰 이름으로 남는다.
- 이름의 각 부분이 `^[a-z_][a-z0-9_$]{0,62}$`에 맞지 않으면 그 테이블은 `other`로 남긴다. 따옴표 이름에 임의의 글을 넣어 로그로 내보내는 것을 막는다.

### 행 수를 세는 법

DBHub 1.5.0의 응답은 `data.statements[]`에 문장마다 `rows`와 `count`가 있다. PostgreSQL에서 `count`는 조회면 받은 행 수, 쓰기면 변경된 행 수다(DBHub 소스 확인).

| 문장 | `result_count`에 더함 | `rows_affected`에 더함 |
|---|---|---|
| 조회 | `rows` 길이 | 더하지 않음 |
| 쓰기 | `rows` 길이 (RETURNING이 있을 때만 0보다 큼) | `count` |
| 종류를 모름 | `rows` 길이 | `rows`가 비었고 `count`가 0보다 클 때만 `count` |

- 문장과 종류는 순서로 짝짓는다. 개수가 다르면 모두 "종류를 모름"으로 센다.
- DBHub에 `max_rows`를 설정하면 잘린 뒤의 행 수다. 에이전트가 실제로 받은 양과 같다.

## 3. 예시

`SELECT * FROM customers c JOIN orders o ON o.customer_id = c.id LIMIT 100`:

```json
{"tool_name": "execute_sql", "action": "read", "resource": "mcp:dbhub", "status": "success",
 "duration_ms": 38, "error_code": null,
 "metadata": {"transport": "stdio", "resource_type": "service", "request_bytes": 83,
              "tables": ["customers", "orders"], "table_count": 2, "result_count": 100}}
```

| 경우 | action | metadata에 추가되는 값 |
|---|---|---|
| `DELETE FROM logs` 성공, 320행 | `delete` | `tables:["logs"]`, `table_count:1`, `result_count:0`, `rows_affected:320` |
| `SELECT`가 DB 오류로 실패 | `read` | `tables`, `table_count` (행 수 없음) |
| 정책으로 차단된 `DROP TABLE users` | `ddl` | `tables:["users"]`, `table_count:1` (행 수 없음) |
| 문법이 틀린 SQL | `unknown` | `request_bytes`만 |
| `search_objects` | `search` | `request_bytes`만 |

## 4. Gateway 변경

- `src/sql-summary.ts` (만듦): `summarizeSql(sql)`은 요청 전체 종류·문장별 종류·테이블을, `summarizeToolCall(도구, arguments)`는 여기에 `search`·`tool_call`과 요청 크기를 더해 돌려준다. 시작할 때 `loadSqlParser()`를 한 번 부른다.
- `src/behavior-logger.ts` (연결함): 요청을 받을 때 `action`·`tables`·`request_bytes`를, 응답을 받을 때 행 수(`countRows`)를 채운다.
- `src/index.ts` (연결함): 시작할 때 분석기를 백그라운드로 불러온다. 불러오기 전 몇 ms 사이의 호출은 `unknown`으로 남는다.
- 요청 쪽 값은 정책 확인 전에 정해지므로 차단된 호출에도 남는다.
- 같은 결과를 1계층 동작 단위 차단에도 쓸 수 있다. 차단에 쓸 때는 `unknown`을 막아야 한다(fail-closed).

SQL 분석기는 **`libpg-query` 18.3.0**(MIT, WASM이라 설치 시 빌드 없음)을 쓴다. PostgreSQL의 실제 문법 분석기라 CTE 안의 쓰기나 여러 문장을 정확히 나눈다.
앞 단어만 보는 방식은 `WITH … DELETE` 같은 SQL을 조회로 잘못 본다.

지켜야 할 것:

- **중계를 늦추거나 바꾸지 않는다.** 분석은 기록용이며 실패해도 요청은 그대로 전달한다.
- 분석기를 불러오지 못하거나 예외가 나면 `unknown`으로 남긴다. SQL이 100,000바이트를 넘으면 분석하지 않는다.
- 분석기의 오류 문구에는 SQL 조각이 들어갈 수 있으므로 stderr에도 남기지 않는다.
- PostgreSQL 문법이 아닌 SQL(MySQL 전용, SQLite PRAGMA 등)은 `unknown`이 될 수 있다.

## 5. 로그 API 변경

- `app/schemas/log.py`의 `Metadata`에 `request_bytes`, `tables`, `table_count`를 추가한다. 모두 선택 필드다.
- `tables`는 문자열 배열로 예외적으로 허용한다. 각 값은 `other` 또는 2절의 이름 규칙(`schema.table`은 두 부분)이어야 하고 최대 10개다.
- metadata 전체 1024바이트 제한, 그 밖의 배열·중첩·모르는 키 거절은 그대로다.
- JSONB라 DB 마이그레이션은 없다. 옛 로그에는 새 키가 없고 `action`이 `tool_call`이다.

**적용 순서: 로그 API를 먼저, Gateway를 나중에.** 옛 로그 API는 새 키를 422로 거절하고, 그 이벤트는 `*.rejected.json`이 되어 자동으로 다시 보내지지 않는다.

## 6. 함께 고친 문서

- GATEWAY_PIPELINE: action과 metadata 설명.
- API_SPEC, DB_SCHEMA: metadata 표와 예시.
- ANOMALY_DETECTION: 2절 데이터, 12절 학습 모델의 구간 특징.

## 7. 검증 (완료 기준)

| # | 확인할 것 | 기대 결과 |
|---|---|---|
| 1 | 종류 | 2절 표의 문장, 여러 문장, CTE 안의 DELETE, EXPLAIN ANALYZE가 맞게 분류 |
| 2 | 테이블 | JOIN·서브쿼리·스키마 이름 포함, CTE 이름 제외, 중복 제거, 11개 이상이면 10개와 전체 수 |
| 3 | 이름 규칙 | 공백·한글·긴 따옴표 이름은 `other` |
| 4 | 행 수 | 조회, 쓰기, RETURNING, 여러 문장, 실패, 차단. **실제 PostgreSQL**과 SQLite 데모에서 확인 |
| 5 | 원문 제외 | SQL의 값·주석·문자열이 이벤트, stderr, 대기 파일에 없음 |
| 6 | 중계 보존 | 전달되는 줄이 바이트 단위로 같고, 분석 실패·큰 SQL에서도 전달됨 |
| 7 | 지연 | 일반 SQL 분석에 걸리는 시간을 측정해 기록 |
| 8 | 로그 API | 새 키 저장·조회, 11개 배열·규칙 밖 이름·1024바이트 초과 422, 옛 형식 201 |
| 9 | 전체 흐름 | Gateway → 로그 API → PostgreSQL에 새 값이 저장됨 |

확인 결과 (Node 24.20, Python 3.13, PostgreSQL 통합 테스트):

| # | 결과 | 근거 |
|---|---|---|
| 1~3, 7 | 확인 | `mcp-gateway/tests/sql-summary.test.mjs`. 분석기 불러오기 약 6 ms(시작 시 한 번), 일반 SQL 1건 평균 약 0.05 ms |
| 4 | 일부 | DBHub 응답 모양으로 조회·쓰기·RETURNING·여러 문장·실패·차단을 확인(`behavior-logger.test.mjs`). SQLite 데모는 조회 성공·실패만 확인(9번). 실제 PostgreSQL 대상 DB에서는 아직 |
| 5 | 확인 | 이벤트에 SQL·값·결과·오류 문구가 없음(`behavior-logger.test.mjs`) |
| 6 | 일부 | 중계 코드는 바꾸지 않았다. 바이트 비교 시험은 아직 |
| 8 | 확인 | `tests/test_unit.py` (가장 긴 경우 1024바이트 안, 규칙 밖 이름·11개·`table_count`보다 많은 이름 422) |
| 9 | 확인 | `tools/verify_gateway_pipeline.py` 방식으로 실제 Gateway(DBHub SQLite 데모) → 새 로그 API → PostgreSQL. 조회 성공은 `read`·`tables:[]`·`result_count:1`, 없는 테이블 조회 실패는 `read`·테이블 1개·행 수 없음으로 저장, SQL 원문 없음 |

Node 22.5에서는 아직 실행해 보지 않았다.

## 8. 한계

- 함수·뷰·트리거가 안에서 접근하는 테이블, DO 블록과 동적 SQL 안의 테이블은 보이지 않는다.
- DBHub에 대상 DB를 여러 개 연결하면 도구 이름 뒤에 DB 이름이 붙어, 지금 Gateway는 `unknown_tool`로 기록한다. 이 경우 SQL도 분석하지 않는다.
- 같은 이름의 테이블이 여러 스키마에 있으면, 스키마를 쓰지 않은 SQL에서는 구분하지 못한다.

## 9. 합의가 필요한 것

1. SQL을 Gateway 안에서 분석하는 것 (Gateway 담당). 현재 원칙을 바꾼다.
2. `action`의 뜻을 `tool_call` 고정에서 SQL 종류로 바꾸는 것, `tables`를 저장하는 것 (로그 API·콘솔 담당).
3. `libpg-query` 의존성 추가 (Gateway 담당).
4. 테이블 이름의 쓰임. 지금은 학습 모델이 처음 쓴 테이블 수를 세는 데만 쓰고, 알림에는 남기지 않는다(ANOMALY_DETECTION 12절).
