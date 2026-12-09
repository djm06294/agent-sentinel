# Admin Frontend (관리자 콘솔)

관리자 백엔드(`admin-backend/`, :8001)를 쓰는 웹 화면입니다. 스펙: `docs/specs/12_관리자FE.md`

- 스택: TypeScript, React 19, Vite 6, Tailwind CSS 4, shadcn/ui, React Router 7, TanStack Query 5, React Hook Form + Zod
- 개발 서버는 `/api` 요청을 관리자 백엔드로 넘깁니다 (`vite.config.ts` 프록시). 다른 주소면 `ADMIN_API_URL`로 바꿉니다.
- 대시보드·행동 로그·이상 알림(`/api/v1/*`)은 로그 서버(`app/`, :8000)로 넘깁니다. 다른 주소면 `LOG_API_URL`로 바꿉니다.

## 화면

| ID | 화면 | 상태 |
|---|---|---|
| F-06 | 접근 정책: 사용자·부서 / 에이전트 / 대상 서버 다중 선택("전체" 포함), 우선순위, 사용 스위치, 삭제 | ✅ |
| F-03 | 사용자: 이메일·부서, 사용 가능한 에이전트 연결, 활성/비활성 (토큰 발급은 준비 중) | ✅ |
| F-04 | 에이전트 종류(Claude Code·Cursor·Codex) 등록, 전역 활성/비활성 | ✅ |
| F-05 | 대상 서버: DB 종류·연결 MCP·데이터베이스 이름, 활성/비활성 | ✅ |
| F-02 | 대시보드: 오늘 호출·차단 비율·판정할 알림·오늘 새 알림, 날짜별 결과 막대(표로 보기), 호출이 많은 사용자·에이전트 | ✅ |
| F-07 | 행동 로그: 목록(기간·사용자·에이전트·결과 필터, 30초마다 갱신), 한 건 상세, 세션별 보기 | ✅ |
| F-08 | 이상 알림: 목록(상태 필터, 30초마다 갱신), 판단 근거·근거 로그, 정상·이상 판정 ([명세](../docs/ANOMALY_DETECTION.md) 8절) | ✅ |
| F-01 | 로그인 | 백엔드 인증(T-03) 후 |

- 시각은 서버 UTC 값을 한국 시간으로 표시합니다.
- 사용자·에이전트·서버는 삭제 대신 비활성화합니다 (비활성이면 정책 확인에서 항상 차단).
- 정책은 겹치면 우선순위 숫자가 가장 작은 정책을 따르고, 같은 숫자에 허용·차단이 섞이면 차단합니다.
- 정책은 지금 서버 단위 전체 허용·차단만 지원합니다. 동작·테이블 단위는 준비 중입니다.

## 실행

먼저 관리자 백엔드를 띄웁니다. 저장소 루트에서 Docker Compose로 띄우는 게 가장 간단합니다 (`.env`에 `CONTROL_POSTGRES_PASSWORD` 또는 `POSTGRES_PASSWORD` 필요). 직접 실행은 `admin-backend/README.md`를 봅니다.

```powershell
docker compose up -d control-db admin-api   # http://127.0.0.1:8001
```

대시보드·행동 로그 화면은 로그 서버가, 이상 알림 화면은 로그 서버와 이상탐지기가 필요합니다.

```powershell
docker compose up -d log-db log-api log-detector   # http://127.0.0.1:8000
```

```powershell
cd admin-frontend
npm ci
npm run dev        # http://localhost:5173
```

```powershell
npm test           # 폼 검증 단위 테스트 (Vitest)
npm run lint
npm run build      # 타입 검사 + 빌드 (dist/)
```

## 구조

```txt
src/
  lib/api.ts             API 타입·클라이언트, 오류 코드 → 화면 문구
  lib/queries.ts         TanStack Query 훅
  lib/schemas.ts         사용자·에이전트·서버 폼 검증 (백엔드 규칙과 맞춤)
  components/ResourcePage.tsx   목록 + 등록/수정 + 활성 스위치 공통 화면
  components/layout/     사이드바 레이아웃
  components/ui/         shadcn/ui 컴포넌트
  pages/policies/        접근 정책 화면과 폼
  pages/ResourcePages.tsx       사용자·에이전트·서버 화면
```
