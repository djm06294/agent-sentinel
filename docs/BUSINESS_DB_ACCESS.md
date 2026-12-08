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

구현 현황: 발급 `POST /api/agent-users/{id}/token`, 폐기 `DELETE /api/agent-users/{id}/token` (구현 완료, 테스트 포함).

## 5. 권한 검사 (2차, 서버)

접근 게이트는 요청마다 다음을 순서대로 확인한다.

1. 토큰이 있고 유효한가 (없거나 폐기되었으면 401)
2. 토큰에 연결된 사용자·에이전트가 대상 DB(`enterprise_db`)에 접근 정책이 있는가 (없으면 403)
3. 요청 유형이 허용되었는가 (조회/변경 구분, 예: 변경 SQL은 별도 허용 필요)
4. 통과하면 DBHub로 전달하고, 결과와 차단 사유를 로그로 남긴다

정책 원본은 `control_db`에 있고 ([deploy/README.md:78](../deploy/README.md:78)), 접근 게이트는 기존 `policy/check` 경로를 호출해 판정을 받는다. 판정 결과는 짧게 캐시할 수 있으나, 권한 변경이 바로 반영되어야 하므로 캐시 시간은 짧게 둔다 (기본 0초, 필요 시 조정).

## 6. 행동로그와의 연결

- 차단된 요청도 로그에 남긴다. 누가, 어떤 DB에, 언제 시도했는지 기록해야 이상탐지에 쓸 수 있다.
- 로그는 기존 `log-api`로 보낸다. 토큰 원문은 로그에 남기지 않는다.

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
- 변경(INSERT/UPDATE/DELETE) SQL을 허용할 대상과 승인 방식
- 토큰 만료 주기 (무기한 vs. 주기 갱신)
- 요청 횟수 제한의 기준 값

## 9-1. PC 설정 (Gateway 원격 모드)

Gateway는 `GATEWAY_REMOTE_URL`이 있으면 PC의 DBHub 대신 서버 게이트로 요청을 중계합니다 ([mcp-gateway/src/remote-bridge.ts](../mcp-gateway/src/remote-bridge.ts)). 설정 예:

| 환경변수 | 값 |
|---|---|
| `GATEWAY_REMOTE_URL` | `https://<서버 주소>/gate/mcp` |
| `GATEWAY_REMOTE_TOKEN` | 관리자 콘솔에서 발급한 사용자 토큰 |
| `GATEWAY_USER_ID` | 콘솔에 등록한 사용자 ID (토큰과 같은 사람) |
| `GATEWAY_DATABASE` | `enterprise_db` |

원격 모드에서는 DBHub 인자(`--dsn` 등)를 쓰지 않습니다. PC에는 DB 접속 정보가 없어도 됩니다. 로컬 SQLite DBHub를 쓰려면 `GATEWAY_REMOTE_URL`을 지정하지 않으면 됩니다.

중계기는 요청을 한 번에 하나씩 보내고, 첫 응답의 세션 ID를 이후 요청에 붙입니다. 게이트가 거부하면(401·403) 해당 요청 id로 JSON-RPC 오류를 돌려줍니다.

## 10. 현재 확인되지 않은 것

- Caddy 기본 인증이 `/api/...` 경로까지 덮는지 (설정 파일 확인 필요)
- DBHub의 인증·접근 제어 기능 지원 여부
- `policy/check`의 MCP 토큰 검사가 실제로 동작하는지 (README는 "인증 없음, T-03 예정"으로 적혀 있음)
