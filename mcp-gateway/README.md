# MCP Gateway (접근 게이트 중계기)

Claude Code의 MCP 메시지를 서버의 접근 게이트로 중계하는 Wrapper입니다. DB에는 서버의 DBHub가 붙고, PC에는 DB 접속 정보가 없습니다.

```txt
[ Claude Code ] ⇄ (stdio) ⇄ [ MCP Gateway ] ⇄ (stdio) ⇄ [ 중계기 ] ⇄ (HTTPS) ⇄ [ 접근 게이트 ] ⇄ [ DBHub ] ⇄ [ 업무 DB ]
                                                         remote-bridge         서버 (access-gate)
```

- 원본 MCP 메시지를 파일로 남기고, `tools/call` 결과를 행동 로그로 서버에 보냅니다.
- `src/remote-bridge.ts`가 요청을 접근 게이트로 보냅니다. 권한 판정은 게이트가 합니다 (아래 [권한 판정](#권한-판정)).
- `src/behavior-logger.ts`가 요청·응답 매칭, 스키마 변환, 디스크 대기열과 HTTP 전송을 담당합니다.
- PC에서 DBHub를 직접 띄우던 로컬 모드(`--dsn`, `--demo`)는 없앴습니다. 실행 인자는 쓰지 않습니다 (예전 등록의 인자는 무시하고 개수만 로그에 남깁니다).

## 요구 사항

- Node.js **22.5.0 이상**

## 설치 및 빌드

```bash
cd mcp-gateway
npm ci
npm run build
```

## Claude Code에 등록하기

`agent-sentinel` 폴더에서 실행합니다. 경로는 각자 PC의 **절대 경로**로 바꿔 주세요.

```bash
claude mcp add agent-sentinel -- node C:/path/to/agent-sentinel/mcp-gateway/dist/index.js
```

1. Claude Code를 다시 시작하면 `/mcp`에 `agent-sentinel`이 연결됩니다. 등록 전에는 `sentinel_enroll`, `sentinel_token_status` 도구만 보입니다.
2. 관리자 콘솔에서 받은 등록 문자열(`ENR-…`, 10분 안에 사용)로 Claude에게 `sentinel_enroll`을 실행하게 합니다. 토큰과 게이트 주소가 토큰 파일(기본 `~/.agent-sentinel/token.json`)에 저장됩니다.
3. 등록이 끝나면 Gateway가 도구 목록이 바뀌었다고 알리고, `execute_sql`, `search_objects`가 나타납니다. 다시 시작할 필요는 없습니다.

한 PC에서 사용자 여러 명을 쓰려면 연결마다 `-e GATEWAY_TOKEN_FILE=C:/Users/<나>/.agent-sentinel/<사용자>-token.json`처럼 토큰 파일을 따로 줍니다. 등록 문자열에 게이트 주소가 들어 있으므로 `GATEWAY_REMOTE_URL`은 보통 필요 없습니다.

토큰이 없거나 거부되거나(401·403) 게이트에 닿지 않아도 MCP 연결은 끊지 않습니다. 이때는 등록·상태 도구만 보이고, 연결 안내문(`instructions`)과 DB 호출 오류에 사유가 들어갑니다.

## 원본 로그 (raw log)

Wrapper가 실행될 때마다 저장소 루트의 `logs/<세션 시작 시각>/` 폴더에 출처별로 저장합니다. `logs/`는 `.gitignore`에 들어 있어 업로드되지 않습니다.

| 파일 | 내용 |
|---|---|
| `1_session.json` | `session_id`, 시작·생존 확인·종료 시각, 중계기 종료 코드 (아래 표) |
| `2_client-requests.jsonl` | **실행한 명령**: Claude Code → 게이트 메시지 (`server/discover`, `tools/list`, `tools/call` 등) |
| `3_dbhub-responses.jsonl` | **돌려받은 결과**: 게이트 → Claude Code 응답 (`success`, 오류 `code`, **조회 결과 행 원문 포함**) |
| `4_dbhub-stderr.log` | 중계기 자체 출력 (게이트 응답 코드, 연결 실패) |

파일 이름과 `1_session.json`의 `dbhub_*` 값은 PC에서 DBHub를 띄우던 때의 이름을 그대로 씁니다.

`1_session.json` 필드

| 필드 | 설명 |
|---|---|
| `session_id` | Wrapper 실행(= MCP 연결) 1회마다 새로 만드는 UUID. 재연결하면 새 값. JSON-RPC `id`는 연결마다 0부터 다시 시작하므로 요청은 `(session_id, id)`로 구분 |
| `started_at` | Wrapper 시작 시각 |
| `last_seen_at` | **마지막 생존 확인 시각** (`heartbeat_ms`마다 갱신). 종료 시각이 아님 |
| `ended_at`, `end_reason` | 종료가 감지됐을 때만 기록. `client_closed`(클라이언트가 연결 닫음), `signal`(SIGINT/SIGTERM), `dbhub_exit`(중계기가 먼저 종료), `dbhub_spawn_error`(중계기 실행 실패) |
| `dbhub_exit_code` | 중계기 종료 코드 (정상 0) |

> **`ended_at`이 없으면** 실행 중이거나 **강제 종료**된 세션입니다. Claude Code는 세션을 끝낼 때 Wrapper를 강제 종료하므로(Windows 실측) 대부분 이 경우입니다. 이때 실제 종료 시각은 `last_seen_at` ~ `last_seen_at + heartbeat_ms` 사이로만 추정할 수 있습니다.

환경변수

| 이름 | 설명 |
|---|---|
| `GATEWAY_TOKEN_FILE` | 토큰 파일 위치 (기본: `~/.agent-sentinel/token.json`). 등록하면 여기에 토큰과 게이트 주소를 저장 |
| `GATEWAY_REMOTE_URL` | 접근 게이트 주소 (예: `https://<서버>/gate/mcp`). 없으면 토큰 파일의 게이트 주소를 씀 |
| `GATEWAY_REMOTE_TOKEN` | 토큰을 환경 변수로 줄 때만 (보통은 토큰 파일) |
| `GATEWAY_LOG_DIR` | 로그 저장 위치 변경 (기본: 저장소 루트 `logs/`) |
| `GATEWAY_HEARTBEAT_MS` | `last_seen_at` 갱신 주기 (기본: 30000) |

## 참고

- stdout은 MCP JSON-RPC 전용입니다. Wrapper에서 디버그 출력이 필요하면 반드시 **stderr**로 보내야 합니다 (stdout에 섞이면 연결이 깨집니다).
- 스펙: `10_MCP서버.md` (T-01 ~ T-09), 데이터 형식: `00_공통_인터페이스.md`

## 행동 로그 서버 자동 저장

등록한 뒤에는 tools/call 결과를 게이트의 `/gate/logs`로 보냅니다. 등록 전이면 http://127.0.0.1:8000/api/v1/logs (루트의 Docker Compose 로그 서버)로 보냅니다. 원본 SQL이나 조회 결과를 이 API로 전송하지 않습니다.

설정, 필드 매핑, 재시도 정책 및 실제 통합 검증 명령: [GATEWAY_PIPELINE.md](../docs/GATEWAY_PIPELINE.md).

```powershell
npm test
```

원본 파일 기록만 필요하면 실행 환경에 GATEWAY_LOG_ENABLED=false를 설정합니다. Gateway는 stdin/stdout 기반 MCP 프로세스이므로 일반 터미널에서 실행하는 것만으로 도구 호출이 발생하지는 않습니다. MCP 클라이언트 또는 통합 검증 스크립트로 호출해야 합니다.

## 권한 판정

PC Gateway에는 정책 검사가 없습니다 (PR D에서 삭제). 중계기가 요청을 접근 게이트로 보내고, 게이트가 사용자·에이전트·쿼리 종류와 테이블을 판정합니다. 차단된 호출은 도구 오류(`isError`)로 돌아오고, Gateway는 그 사유 코드를 행동 로그에 `status=denied`, `error_code=사유`로 기록합니다.

- 에이전트 종류는 중계기가 `initialize`의 `clientInfo`로 알아내서 `X-Agent-Id`로 보냅니다. `GATEWAY_AGENT_ID`가 있으면 그 값을 씁니다.
