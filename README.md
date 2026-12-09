# Agent Sentinel

AI 에이전트(Claude Code)가 DB에 보내는 명령을 MCP Gateway가 중계하며 감시한다.
1계층은 정책으로 호출마다 허용·차단하고, 2계층은 허용된 호출 중 평소와 다른 행동을 찾아 관리자에게 알린다.
모든 호출은 원문 없는 행동 로그로 남는다.

| 폴더 | 역할 | 문서 |
|---|---|---|
| `mcp-gateway/` | Claude Code ⇄ DBHub 중계, 원본 로그, 정책 확인, 행동 로그 전송 | [README](mcp-gateway/README.md), [GATEWAY_PIPELINE](docs/GATEWAY_PIPELINE.md) |
| `app/` | 로그 API(:8000): 행동 로그 저장·조회, 이상 알림 조회·판정 | [API_SPEC](docs/API_SPEC.md), [DB_SCHEMA](docs/DB_SCHEMA.md) |
| `app/detector/` | 2계층 이상탐지기 (Compose `log-detector`) | [ANOMALY_DETECTION](docs/ANOMALY_DETECTION.md) |
| `admin-backend/` | 관리자 API(:8001): 사용자·에이전트·대상 서버·접근 정책, 정책 확인 | [README](admin-backend/README.md) |
| `admin-frontend/` | 관리자 콘솔(:5173) | [README](admin-frontend/README.md) |
| `deploy/` | 데모 서버 배포 (Lightsail + Caddy HTTPS·접근 제한) | [README](deploy/README.md) |

## 실행

Docker Desktop(Linux containers, Compose v2)이 필요하다. 저장소 루트에서 실행한다.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # POSTGRES_PASSWORD를 로컬 전용 값으로 바꾼다
docker compose up -d --build
Invoke-RestMethod http://localhost:8000/ready
```

- Swagger: 로그 API http://localhost:8000/docs, 관리자 API http://localhost:8001/docs
- `log-migrate`·`admin-migrate` 서비스가 `alembic upgrade head`로 스키마를 만든다 (앱 시작 때는 하지 않는다). 데이터는 named volume에 남고, `docker compose down -v`는 데이터를 지운다.
- `.env`의 비밀번호를 바꿔도 이미 만든 volume의 DB 계정 비밀번호는 바뀌지 않는다.

로컬 Python 실행과 테스트는 [TEST_GUIDE](docs/TEST_GUIDE.md)를 따른다.
계속 켜 두는 데모 서버 배포는 [deploy/README](deploy/README.md)를 따른다.

## 지켜야 할 것

- 행동 로그에는 SQL·프롬프트·도구 출력 원문을 넣지 않는다. 원문은 Gateway의 로컬 `logs/`에만 남고 Git에서 제외된다.
- API는 127.0.0.1에만 열려 있고 아직 인증이 없다. 원격으로 연동하기 전에 인증·TLS가 필요하다.
- `.env`, `logs/`, 가상환경, DB 데이터는 커밋하지 않는다.
- API_SPEC·DB_SCHEMA의 필드를 바꿀 때는 Gateway·콘솔 담당과 합의한다.
