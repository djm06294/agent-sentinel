# Gateway → 로그 API → PostgreSQL

Gateway는 `tools/call`의 결과를 원문 없는 행동 이벤트로 바꿔 로그 API(`POST /api/v1/logs`)로 보낸다.
Gateway 설치와 Claude Code 등록은 [mcp-gateway/README](../mcp-gateway/README.md)를 따른다.

## 환경변수

| 변수 | 기본값 / 의미 |
|---|---|
| GATEWAY_LOG_API_URL | 지정하지 않으면 등록된 게이트의 `/logs`, 등록도 없으면 http://127.0.0.1:8000/api/v1/logs (POST 전체 경로). 서버로 직접 보낼 때는 `https://<접속 주소>/gate/logs` |
| GATEWAY_LOG_TOKEN | 없음. 사용자 토큰(Bearer). 지정하지 않으면 GATEWAY_REMOTE_TOKEN, 그것도 없으면 토큰 파일의 토큰을 쓴다. https나 같은 PC 주소가 아니면 보내지 않고 시작에 실패한다 |
| GATEWAY_TOKEN_FILE | 등록 파일 위치. 기본 `~/.agent-sentinel/token.json`. 등록 응답에 토큰이 있으므로 사용자만 읽을 수 있게 저장한다 (docs/BUSINESS_DB_ACCESS.md 4-1절) |
| GATEWAY_LOG_ENABLED | true. false면 원본 파일만 기록한다 |
| GATEWAY_USER_ID | local-user. 관리자 콘솔에 등록한 사용자 ID |
| GATEWAY_AGENT_ID | 없음. 지정하지 않으면 MCP initialize의 clientInfo로 에이전트 종류(claude_code·cursor·codex)를 알아낸다. 모르는 클라이언트는 unknown_agent. 지정하면 그 값으로 고정 |
| GATEWAY_OUTBOX_DIR | GATEWAY_LOG_DIR 아래 behavior-outbox |
| GATEWAY_LOG_DIR | 저장소 logs/ (원본 파일과 기본 대기열 위치) |

Gateway는 Python용 .env를 읽지 않는다. MCP 클라이언트의 환경 설정으로 지정한다. user_id·agent_id는 인증된 신원이 아니라 라벨이다. 서버로 보낼 때 user_id는 토큰의 사용자로 바뀐다.

## 로컬 도구 (에이전트가 직접 부른다)

Gateway는 MCP 도구 목록에 두 도구를 덧붙인다. DBHub로 보내지 않고 Gateway가 답하며, DB 행동 로그에도 남기지 않는다. 토큰 값은 응답에 나오지 않는다.

- `sentinel_token_status`: 이 PC의 사용자 토큰이 누구의 것인지, 만료 시각과 남은 일수, 대기 중인 로그 수를 알려 준다.
- `sentinel_enroll`(인자 `enrollment`): 관리자가 준 등록 문자열(`ENR-`로 시작)로 토큰을 받아 토큰 파일에 저장한다. 등록 문자열은 한 번만 쓸 수 있다.

## 필드 매핑

- tools/call만 수집한다. initialize, tools/list, 알림은 행동 로그에 넣지 않는다.
- session_id: Gateway 실행(= MCP 연결) 1회마다 새 UUID.
- request_id: 호출마다 새 UUID. JSON-RPC 원래 id는 저장하지 않는다.
- sequence_no: 요청을 받은 순서대로 0부터. 응답 순서가 바뀌어도 유지한다.
- timestamp: 요청 수신 시각. duration_ms: 응답까지 걸린 시간.
- tool_name: execute_sql 또는 search_objects. 그 밖의 도구는 unknown_tool.
- action: execute_sql이면 Gateway 안에서 SQL을 분석한 종류(read·insert·update·delete·ddl·privilege·other·unknown), search_objects면 search, 그 밖은 tool_call. resource=mcp:dbhub 고정. 규칙은 [GATEWAY_LOG_SPEC](GATEWAY_LOG_SPEC.md).
- 성공 응답은 success. JSON-RPC 오류, isError, DBHub success=false는 failure와 고정 오류 코드.
- 120초 동안 응답이 없으면 MCP_RESPONSE_TIMEOUT, 종료 때까지 응답이 없으면 MCP_SESSION_ENDED. 실제 DB 작업의 성패는 모르며, 뒤늦은 응답으로 이벤트를 고치지 않는다.
- metadata: transport=stdio, resource_type=service, request_bytes(요청 크기), tables·table_count(SQL의 테이블 이름과 수), result_count·rows_affected(받은 행 수, 바뀐 행 수). 모르는 값은 키를 생략한다. SQL, 인수, 결과 행, 오류 메시지 원문은 보내지 않는다.
- 접근 게이트가 차단한 호출은 DBHub로 보내지 않고 도구 오류(`isError`)로 돌아온다. Gateway는 그 사유 코드를 status=denied, error_code=사유로 남긴다. 권한 판정은 서버가 한다 (docs/BUSINESS_DB_ACCESS.md 5절).

## 전송·실패 처리

이벤트를 `*.pending.json`으로 디스크에 먼저 쓰고 비동기로 전송한다. 로그 API가 멈춰도 MCP 응답은 기다리지 않는다.

| 결과 | 처리 |
|---|---|
| 201 | log_id를 receipts.jsonl에 기록하고 대기 파일 삭제 |
| 409 duplicate_log | 같은 세션·순번이 이미 있음. 완료로 처리 |
| 400·404·405·413·422 | `*.rejected.json`으로 보존. 수동 처리 필요 |
| 401·403 (토큰 없음·틀림·만료, 사용자 비활성) | `*.pending.json`을 그대로 두고 1분 동안 다시 보내지 않는다. 토큰이 바뀌면(등록) 바로 다시 보낸다 |
| 연결 실패, 그 밖의 오류 | 파일을 남기고 다음 주기·다음 실행에서 다시 전송 |

- 요청 제한 시간 2초, 5초마다 최대 100건.
- 정상 종료 때 최대 약 5초 더 전송하고 남은 파일은 다음 실행에서 보낸다. 응답 전에 강제 종료된 호출은 복구되지 않는다.
- 동시에 추적하는 미응답 호출은 최대 1000건. 넘으면 stderr에 경고하고 그 호출은 기록하지 않는다.

## 검증

```powershell
npm.cmd --prefix mcp-gateway test
.venv/Scripts/python.exe tools/verify_gateway_pipeline.py
```

두 번째 명령은 Compose의 로그 API·DB가 떠 있고 mcp-gateway를 빌드(`npm ci`, `npm run build`)한 상태에서 실행한다.
실제 Gateway로 정상·실패 호출 2건을 저장하고 API 응답과 DB 값을 대조한다. 업무 DB 호출에는 스크립트 안의 가짜 접근 게이트가 답한다.
