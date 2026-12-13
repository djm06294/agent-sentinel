# 업무 DB 접근 설계 (A안: DBHub를 데모 서버에 배치)

상태: 초안 (구현 전). 결정 필요 항목은 마지막 절에 모았다.

## 1. 목적

에이전트(Claude Code)가 업무 DB(`enterprise_db`)를 조회할 때, 요청을 보낸 사용자가 해당 DB에 접근 권한이 있는지 **서버 쪽에서도** 확인한다. 권한이 없으면 SQL을 실행하기 전에 차단한다.

## 2. 배경

- 현재 정책 검사(1계층)는 각 PC의 Gateway가 수행한다 ([mcp-gateway/src/index.ts](../mcp-gateway/src/index.ts)). 정상 경로로 들어온 요청만 검사를 받는다.
- 업무 DB는 데모 서버 안에서만 접근 가능하다 (포트 미공개, [deploy/compose.deploy.yaml](../deploy/compose.deploy.yaml)).
- 따라서 DBHub를 서버에 올리면, 서버 주소를 직접 호출하는 요청은 PC의 Gateway 검사를 거치지 않는다. 서버가 자체적으로 누구인지 확인하고 정책을 적용해야 한다.

## 3. 구성

```
[PC]                                   [데모 서버 (Lightsail)]
Claude Code                            Caddy (HTTPS, 기본 인증 없음 → 토큰 검사)
  → mcp-gateway (정책 검사 1차)  ──TLS──→ 접근 게이트 (토큰 확인 + 정책 검사 2차)
                                              → DBHub → business-db (enterprise_db)
```

- **PC의 Gateway**: 기존 1차 정책 검사를 유지한다. 서버 호출 시 PC별 토큰을 헤더에 넣는다.
- **접근 게이트(신규)**: 서버에서 DBHub 앞에 놓는 얇은 프록시. 토큰을 검사하고, 허용된 요청만 DBHub로 넘긴다.
- **DBHub**: 서버 Compose 안에서만 접근 가능한 내부 서비스로 둔다. 외부 포트를 열지 않는다.
- **business-db**: 기존 설정 그대로 (포트 미공개).

## 4. 인증 방식

| 항목 | 결정 (안) | 이유 |
|---|---|---|
| 인증 수단 | PC(사용자 단말)별 불투명 토큰(긴 무작위 문자열) | 구현이 단순하고 폐기가 쉬움 |
| 토큰 저장 (서버) | 해시(SHA-256)만 저장, 원문은 발급 시 한 번만 표시 | DB 유출 시 토큰 재사용 방지 |
| 토큰 전달 | `Authorization: Bearer <token>` 헤더 | 표준 방식 |
| 토큰 발급·폐기 | 관리자 콘솔(admin-api)에서 발급·폐기 | 기존 에이전트·사용자 관리와 같은 곳 |
| 전송 구간 | HTTPS (Caddy 자동 인증서) | 토큰이 평문으로 전송되지 않도록 |
| 토큰 보관 (PC) | Gateway `.env` 또는 OS 자격 증명 저장소, Git 제외 | 유출 시 폐기 가능 |

토큰은 **사용자 단위**로 발급한다. 기존 스키마에 `agent_user.token_hash`가 이미 있어([admin-backend/admin_api/models.py:33](../admin-backend/admin_api/models.py:33)) 마이그레이션 없이 그대로 쓴다. 한 사용자가 여러 PC를 쓰면 같은 토큰을 각 PC에 넣는다. PC별로 나누려면 별도 테이블이 필요하므로, 필요해질 때 바꾼다.

재발급하면 기존 토큰은 즉시 무효가 된다. 폐기 API는 토큰을 지운다.

구현 현황: 발급 `POST /api/agent-users/{id}/token`(기간 `expires_in_days`, 기본 90일·최대 365일), 만료 시각 변경 `PATCH`(토큰 값은 그대로), 상태 조회 `GET`, 폐기 `DELETE` (구현 완료, 테스트 포함). 사용자 PC에는 아래 4-1절의 등록 문자열로 전달한다.

## 4-1. 토큰 기한과 PC 등록 (구현 완료)

- **만료**: 토큰마다 만료 시각이 있다. 만료되었거나 만료 시각이 비어 있으면 게이트가 401 `TOKEN_EXPIRED`로 거절한다. 관리자는 발급할 때 기간을 정하고, 나중에 `PATCH`로 만료 시각을 바꿀 수 있다 (지금부터 최대 365일).
- **등록 문자열**: 관리자가 `POST /api/agent-users/{id}/enrollment`로 만든다. `ENR-`로 시작하는 한 줄이며, 게이트 주소와 1회용 등록 코드를 담는다. 10분 안에 한 번만 쓸 수 있다. 토큰은 들어 있지 않다.
- **등록**: 사용자는 등록 문자열을 에이전트에게 전한다. 에이전트가 `sentinel_enroll` 도구로 게이트에 보내면 토큰이 발급되어 PC의 사용자 전용 파일(기본 `~/.agent-sentinel/token.json`, `GATEWAY_TOKEN_FILE`로 바꿀 수 있음)에 저장된다. 토큰 값은 대화에 나오지 않는다. 등록하면 같은 사용자의 기존 토큰은 무효가 된다 (다른 PC의 토큰도 포함).
- **확인**: 에이전트가 `sentinel_token_status` 도구로 사용자, 만료 시각, 남은 일수, 대기 중인 로그 수를 본다. 게이트의 `GET /token`을 그 토큰으로 호출한 결과다.
- **거절 사유**: 게이트는 401 응답에 `reason`을 담는다. `TOKEN_MISSING`(헤더 없음), `TOKEN_INVALID`(틀림·폐기), `TOKEN_EXPIRED`(만료, `expires_at` 포함). 등록 코드는 `ENROLL_CODE_INVALID`(잘못되었거나 이미 쓰임), `ENROLL_CODE_EXPIRED`(10분 지남). 사용자가 비활성이면 403 `USER_INACTIVE`.
- **로그 전송**: 토큰이 없거나 틀리거나 만료되면 Gateway는 행동 이벤트를 대기 파일로 남기고 1분 뒤에 다시 보낸다. 등록되면 대기 파일이 바로 전송된다. 등록 전의 기록을 소급해서 올리지는 않는다.

## 5. 권한 검사 (2차, 서버)

접근 게이트는 MCP 요청마다 다음을 순서대로 확인한다 (권한 고도화, `policy-v2-pr-spec.md`).

1. 토큰이 있고 유효한가 (없거나 폐기되었거나 만료되었으면 401, `reason`으로 사유를 알려 준다)
2. 사용자·에이전트(`X-Agent-Id`)·대상 DB가 있고 활성인가, 사용자에게 그 에이전트가 할당되어 있는가 (아니면 403)
3. SQL이 있으면 게이트가 직접 분석한다 (`access_gate/mcp_policy.py`, `admin_api/sql_analysis.py`). 쿼리 종류(read·insert·update·delete·ddl·privilege·copy·other·unknown)와 테이블별 종류를 얻는다
4. 종류가 `privilege`·`copy`·`other`·`unknown`이거나 `ddl`(기본 설정)이면 차단한다. 테이블 이름이 규칙 밖이면 차단한다
5. 테이블마다 덮는 정책 중 우선순위가 가장 작은 것이 권한 수준을 정한다. 수준이 쿼리 종류보다 낮으면 차단한다 (`INSUFFICIENT_PERMISSION` 등)
6. 허용되면 연결에 맞는 DBHub 도구로 보낸다. 쓰기는 `execute_sql_biz_rw`, 읽기는 `execute_sql_biz_ro`
7. 차단은 DBHub로 보내지 않고 도구 오류(`isError`)로 사유 코드·한국어 설명·테이블·정책 이름을 돌려준다. 에이전트가 사유를 읽고 다음 행동을 정할 수 있게 하기 위해서다. 사용자·에이전트·서버 확인에서 막힌 요청은 HTTP 403이다

정책은 `control_db`에 있고 ([deploy/README.md:78](../deploy/README.md:78)), 판정할 때마다 읽는다. 캐시하지 않으므로 정책을 바꾸면 다음 요청부터 바로 반영된다.
권한 수준: `NO_ACCESS`(접근 금지) < `READ_ONLY`(SELECT) < `READ_WRITE`(SELECT·INSERT·UPDATE·DELETE) < `ADMIN`(DDL, 아직 차단됨).
업무 DB 계정: `sentinel_biz_ro`(읽기 전용)와 `sentinel_biz_rw`(조회·변경, TRUNCATE·DDL 불가). DBHub 한 개에 두 연결이 있다 (`deploy/dbhub-entrypoint.sh`).

한계: 함수·트리거 안에서 일어나는 쓰기는 분석으로 보이지 않는다. 그래서 읽기 요청은 읽기 전용 연결로 보낸다. `X-Agent-Id`는 PC가 알려 주는 라벨이고, 사용자는 토큰으로 증명된다.

## 6. 행동로그와의 연결

- 차단된 요청도 로그에 남긴다. 누가, 어떤 DB에, 언제 시도했는지 기록해야 이상탐지에 쓸 수 있다.
- 로그는 접근 게이트의 `POST /gate/logs`로 보내고, 게이트가 토큰을 확인한 뒤 `log-api`로 넘긴다. user_id는 토큰의 사용자로 바꾼다. 정책 판단은 하지 않으므로 차단된 시도도 기록된다.
- 로그 조회·삭제는 이 경로에 없다. 관리자 웹 인증으로만 접근한다.
- 토큰 원문은 로그에 남기지 않는다.

## 7. 요청 횟수 제한 (별도 작업)

인증과 별개로 PC 또는 토큰 단위 요청 횟수 제한을 나중에 붙인다. 데모 서버는 메모리 2GB 규모이므로, 대량 요청으로 응답이 느려지거나 멈추는 상황을 막기 위한 장치다.

## 8. 구현 순서 (안)

1. 토큰 발급·폐기 API와 DB 테이블 추가 (`control_db`, 마이그레이션)
2. 접근 게이트 구현 (토큰 검사 → 정책 검사 → DBHub 전달)
3. 서버 Compose에 DBHub와 접근 게이트 추가 (외부 포트 미공개)
4. Gateway에 토큰 전달 설정 추가, 1차 검사 유지
5. 차단·허용 시나리오 테스트 (토큰 없음, 폐기된 토큰, 권한 없음, 권한 있음)
6. 데모 서버 배포 후 확인

## 9. 결정 필요 항목

- 접근 게이트를 별도 서비스로 만들지, admin-api에 넣을지
- DBHub 자체에 토큰 검사 기능이 있는지 (있다면 프록시를 생략할 수 있음) — DBHub 문서 확인 필요
- 변경(INSERT/UPDATE/DELETE) 권한은 정책의 `READ_WRITE` 수준으로 정한다. 위험 작업의 승인 절차는 후속 과제
- ~~토큰 만료 주기~~: 발급할 때 기간을 정한다 (기본 90일, 최대 365일). 관리자는 만료 시각을 바꿀 수 있다 (4-1절)
- 요청 횟수 제한의 기준 값

## 9-1. PC 설정 (Gateway)

Gateway는 언제나 서버 게이트로 요청을 중계합니다 ([mcp-gateway/src/remote-bridge.ts](../mcp-gateway/src/remote-bridge.ts)). PC에서 DBHub를 띄우던 로컬 모드(`--dsn`, `--demo`)는 없앴고, PC에는 DB 접속 정보가 없습니다. 등록 방법은 [mcp-gateway/README.md](../mcp-gateway/README.md)에 있습니다.

| 환경변수 | 값 |
|---|---|
| `GATEWAY_TOKEN_FILE` | (선택) 토큰 파일 위치. 기본 `~/.agent-sentinel/token.json`. 4-1절의 등록으로 토큰과 게이트 주소가 여기에 저장된다 |
| `GATEWAY_REMOTE_URL` | (선택) `https://<서버 주소>/gate/mcp`. 없으면 토큰 파일의 게이트 주소를 쓴다 |
| `GATEWAY_REMOTE_TOKEN` | (선택) 환경 변수로 토큰을 줄 때만 |

행동 로그의 사용자는 게이트가 토큰으로 정하므로 `GATEWAY_USER_ID`는 없어도 됩니다.

중계기는 요청을 한 번에 하나씩 보내고, 첫 응답의 세션 ID를 이후 요청에 붙입니다. 게이트가 거부하거나(401·403) 게이트에 닿지 않으면 연결은 유지합니다. `initialize`와 `tools/list`에는 중계기가 직접 답해 등록·상태 도구(`sentinel_enroll`, `sentinel_token_status`)를 쓸 수 있게 하고, `initialize`의 안내문과 그 밖의 요청 오류 메시지에 게이트의 `reason`(예: `TOKEN_EXPIRED`)을 넣습니다. 그래서 에이전트가 거절 사유를 볼 수 있습니다. 등록에 성공하면 Gateway가 `notifications/tools/list_changed`를 보내 DB 도구가 바로 나타납니다.

## 10. 현재 확인되지 않은 것

- ~~Caddy 기본 인증이 `/api/...` 경로까지 덮는지~~: 기본 인증 대신 첫 화면 관리자 로그인 쿠키를 Caddy `forward_auth`로 `/api/*` 전체에서 확인한다 (로그인·사용자 자가 등록 API만 예외, deploy/Caddyfile)
- ~~DBHub의 인증·접근 제어 기능 지원 여부~~: DBHub 1.5.0은 TOML의 `[[sources]]`·`[[tools]]`(`readonly`)로 연결 두 개를 두고 도구 이름을 연결별로 만든다 (PR B에서 실제로 확인). 게이트 호출은 `DBHUB_AUTH_TOKEN`으로 막는다
- `policy/check`는 관리자 로그인 쿠키 뒤에 있다 (Caddy). 게이트·Gateway 전용 인증은 아직 없다
