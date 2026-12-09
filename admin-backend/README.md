# Admin Backend (관리자 백엔드)

관리자 웹과 MCP Gateway가 쓰는 REST API입니다. 사용자·에이전트·대상 서버·접근 정책을 관리하고,
Gateway가 SQL 실행 전에 물어보는 **정책 확인 API**를 제공합니다. 스펙: `docs/specs/11_관리자백엔드.md`

```txt
[ 관리자 FE ] ──REST──▶ [ Admin API :8001 ] ──▶ [ control_db (PostgreSQL) ]
[ MCP Gateway ] ──POST /api/policy/check──▶ ┘
```

- 로그 수신 API(`app/`, :8000)와 DB(`sentinel_logs`)는 서영님 서비스이고, 이 서비스는 별도 DB(`control_db`)를 씁니다.
- **아직 인증이 없습니다** (T-03 예정). 127.0.0.1에만 열어서 로컬 개발용으로만 씁니다.

## API

Swagger: http://localhost:8001/docs

| ID | Method · Path | 용도 |
|---|---|---|
| B-02 | `GET/POST /api/agent-users`, `GET/PATCH/DELETE /api/agent-users/{id}`, `GET /api/departments` | 사용자 관리·승인(`is_approved`)·삭제, 부서 목록 |
| 첫 화면 | `POST /api/admin/login`·`logout`, `GET /api/admin/session`, `GET /api/self/agents`, `POST /api/self/register`·`login`·`logout`, `GET /api/self/me` | 관리자 로그인(`ADMIN_CONSOLE_USER`·`ADMIN_CONSOLE_PASSWORD_HASH`, 비우면 개발 모드), 사용자 자가 등록(승인 대기로 생성)·로그인(ID·이름·부서)·본인 정보와 토큰 상태 (admin_api/auth_routes.py) |
| B-03 | `GET/POST /api/agents`, `GET/PATCH /api/agents/{id}` | 에이전트 종류 관리 |
| B-04 | `GET/POST /api/servers`, `GET/PATCH /api/servers/{id}` | 대상 서버 관리 |
| B-05 | `GET/POST /api/policies`, `GET/PATCH/DELETE /api/policies/{id}` | 접근 정책 관리 |
| B-06 | `POST /api/policy/check` | 정책 확인 (Gateway 전용) |
| - | `GET /health`, `GET /ready` | 상태 확인 |

- 사용자·에이전트·서버는 삭제 대신 `is_active: false`로 비활성화합니다.
- 오류 응답: `{"error": {"code": "...", "message": "...", "fields": [{"loc": ["id"], "msg": "..."}]}}`
  - `validation_error`(422), `invalid_reference`(422, 없는 사용자·에이전트·서버·부서를 가리킴), `already_exists`(409), `not_found`(404)

### 관리 항목

| 항목 | 필드 | 설명 |
|---|---|---|
| 사용자 | `id`, `name`, `department`, `agent_ids`, `is_active`, `has_token` | `id`는 행동 로그의 `user_id`(Gateway `GATEWAY_USER_ID`). `department`는 정해진 목록(연구개발팀·생산관리팀·품질관리팀·구매팀·경영지원팀)에서 고른다. 삭제하면 정책의 `user_ids`에서도 빠진다. `agent_ids`는 이 사용자가 쓸 수 있는 에이전트 종류. 토큰 발급·폐기는 T-03 |
| 에이전트 | `id`(`claude_code`·`cursor`·`codex` 중 하나), `name`, `is_active` | 사람별이 아닌 **종류** 단위. `id`는 행동 로그의 `agent_id`이며 Gateway가 MCP `clientInfo`로 알아냄 |
| 대상 서버 | `id`, `name`, `db_type`(`POSTGRESQL` 등), `mcp_type`(`DBHUB`), `database` | 접속 주소·비밀번호는 Gateway 설정에 두고 여기서는 보관하지 않음. `database`로 Gateway 요청과 서버를 맞춤 |
| 접근 정책 | `name`, `permission_level`, `priority`, `all_users`·`user_ids`·`departments`, `all_agents`·`agent_ids`, `all_servers`·`server_ids`, `all_schemas`·`schema_names`, `all_tables`·`table_names`, `is_active`, `description`, `created_by`·`updated_by` | (사용자·부서) × 에이전트 × 대상 서버 × 스키마·테이블 → 권한 수준. `permission_level`은 `NO_ACCESS`·`READ_ONLY`·`READ_WRITE`·`ADMIN`. `all_*`가 참이면 "전체"이고 목록은 비움. 테이블 이름은 `스키마.테이블` 소문자. `created_by`·`updated_by`는 `X-Admin-User` 헤더 값 |

### 정책 판단 규칙 (권한 고도화)

1. 사용자·에이전트·대상 서버가 없거나 비활성이면 **DENY** (`UNKNOWN_*`, `*_INACTIVE`)
2. 사용자의 `agent_ids`에 없는 에이전트로 오면 **DENY** (`AGENT_NOT_ASSIGNED`)
3. `action`이 `identity`(initialize 등 SQL 없는 요청)면 여기서 **ALLOW**
4. `privilege`(GRANT 등)·`copy`(COPY)·`other`(SET 등)는 **DENY** `ACTION_NOT_ALLOWED`, 파싱 실패는 `SQL_UNPARSABLE`, DDL은 `DDL_DISABLED` (`ADMIN_POLICY_ALLOW_DDL=true`일 때만 다음 단계로)
5. 테이블마다 덮는 정책(스키마·테이블 범위) 중 **`priority`가 가장 작은 것**이 결정 정책. 같은 숫자면 **낮은 수준**이 이김
   - 결정 정책이 `NO_ACCESS`면 **DENY** `TABLE_NO_ACCESS`, 어떤 정책도 덮지 않으면 `TABLE_NOT_ALLOWED`
   - 쿼리 종류가 요구하는 수준보다 낮으면 **DENY** `INSUFFICIENT_PERMISSION` (SELECT→`READ_ONLY`, INSERT·UPDATE·DELETE→`READ_WRITE`, DDL→`ADMIN`)
   - 처음 막힌 테이블에서 멈추고, 그 테이블·정책·필요 수준·현재 수준을 돌려줌
6. 테이블이 없는 읽기(`SELECT 1`, `search_objects`)는 정책 전체로 봄. 맞는 정책이 없으면 `NO_MATCHING_POLICY`
7. 모두 통과하면 **ALLOW**. 쓰기가 있으면 `route=rw`, 아니면 `route=ro`

`sql` 필드를 보내면 서버가 직접 분석해서 `action`과 `tables`를 채웁니다 (관리자 웹 정책 시험용). 분석 규칙은 `admin_api/sql_analysis.py`에 있습니다.

```json
// POST /api/policy/check
{ "user_id": "kim", "agent_id": "claude_code", "database": "enterprise_db",
  "action": "identity", "tables": [], "sql": "UPDATE tasks SET status = 'done' WHERE task_id = 1" }
// 200 (차단 예)
{ "decision": "DENY", "reason": "INSUFFICIENT_PERMISSION", "table": "public.tasks",
  "required_level": "READ_WRITE", "granted_level": "READ_ONLY", "policy_name": "연구개발팀 조회",
  "message": "public.tasks 테이블에 UPDATE 권한이 없습니다. 현재 권한: READ_ONLY (정책 '연구개발팀 조회')", ... }
```

`server_id`를 보내면 그 서버로, 없으면 `database` 이름이 같은 서버로 판단합니다. `ADMIN_POLICY_ALLOW_DDL`은 DDL 판정을 켜는 설정이며 기본값은 `false`입니다.

## 실행

**Docker (저장소 루트에서)**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # POSTGRES_PASSWORD 설정
docker compose up -d --build control-db admin-api
Invoke-RestMethod http://localhost:8001/ready
```

`alembic upgrade head`로 테이블을 만듭니다. API가 시작할 때는 하지 않고, `admin-migrate` 서비스가 소유자 계정으로 한 번 실행합니다 (PR F-2). 런타임은 DML 권한만 있는 `sentinel_admin_app`(배포 시)으로 접속합니다. `CONTROL_POSTGRES_PASSWORD`를 비워 두면 `POSTGRES_PASSWORD`를 같이 씁니다.

**로컬 Python (이 폴더에서)**

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q          # SQLite 인메모리로 실행, Docker 불필요

# control-db만 Docker로 띄우고 API는 호스트에서 실행 (저장소 루트에서 DB 실행)
#   docker compose -f compose.yaml -f compose.local.yaml up -d control-db
$env:ADMIN_DB_PASSWORD = "<.env의 비밀번호>"   # ADMIN_DB_PORT 기본값 5434
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\uvicorn.exe admin_api.main:app --host 127.0.0.1 --port 8001 --reload
```

환경변수 (`ADMIN_` 접두어)

| 이름 | 기본값 |
|---|---|
| `ADMIN_DB_HOST` / `ADMIN_DB_PORT` | `localhost` / `5434` |
| `ADMIN_DB_NAME` / `ADMIN_DB_USER` / `ADMIN_DB_PASSWORD` | `control_db` / `sentinel_admin` / (없음) |
| `ADMIN_DATABASE_URL` | 지정하면 위 값 대신 사용 (예: `sqlite:///./control.db`) |
| `ADMIN_CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` (관리자 FE 개발 서버) |

## TODO

- T-03 관리자 로그인(B-01)과 API 인증, `policy/check` 전용 토큰
- 사용자 토큰 발급·폐기 (해시만 저장, T-03과 함께)
- B-07 로그 조회, B-08 통계
- 권한 고도화: 동작(조회/추가/수정/삭제)·스키마·테이블 단위 정책 (Gateway SQL 분석 필요)
