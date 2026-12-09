"""접근 게이트: DBHub 앞에 서서 모든 MCP 요청을 검사한 뒤 DBHub로 넘긴다.

요청 순서 (docs/BUSINESS_DB_ACCESS.md 5절)
1. Authorization 헤더의 사용자 토큰을 확인한다 (없거나 틀리거나 폐기되었거나 만료되었으면 401)
2. 사용자·에이전트·대상 DB로 정책을 판단한다 (admin_api.policy_engine 재사용, 거부면 403)
3. 통과한 요청만 DBHub /mcp로 전달한다. DBHub에는 게이트 전용 토큰을 붙인다.

401 응답의 reason
- TOKEN_MISSING: Authorization: Bearer 헤더가 없다
- TOKEN_INVALID: 토큰 형식이 아니거나 맞지 않거나 폐기되었다
- TOKEN_EXPIRED: 토큰은 맞지만 만료되었다 (expires_at을 같이 돌려준다)

사용자 토큰 상태 (GET /token)
- 토큰으로 자기 상태를 묻는다: 사용자 ID, 만료 시각, 남은 일수. Gateway의 sentinel_token_status가 쓴다.

등록 (POST /enroll)
- 관리자가 만든 1회용 등록 코드를 토큰으로 바꾼다. 토큰 없이 호출하므로 코드가 인증이다.
- 성공하면 토큰을 한 번 돌려준다. 같은 코드는 다시 쓸 수 없다.

로그 수집 (POST /logs)
- PC의 Gateway가 행동 로그 1건을 보낸다. 같은 사용자 토큰으로 확인하고, user_id는 토큰의 사용자로 바꿔서 log-api로 넘긴다.
- 정책 판단은 하지 않는다. 차단된 시도도 로그로 남아야 하기 때문이다.
- 토큰 문제는 401, 사용자가 비활성이면 403. 이 둘은 로그 API에 닿지 않는다.

알려진 한계 (다음 단계에서 해결)
- 응답은 전부 받아서 한 번에 돌려준다. MCP 스트리밍(SSE) 응답도 이 방식으로 전달되므로 큰 결과는 느릴 수 있다.
- 에이전트 종류는 X-Agent-Id 헤더로 받는다. 사용자 토큰으로는 에이전트를 증명하지 않는다.
- 등록 코드 시도 횟수 제한은 없다. 코드가 192비트 무작위 값이라 맞히기는 사실상 불가능하다.
"""
import json
from datetime import datetime, timedelta

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from admin_api import policy_engine, tokens
from admin_api.models import AgentUser, EnrollmentCode
from admin_api.schemas import PolicyCheckRequest

MAX_LOG_BYTES = 16 * 1024  # 행동 로그 1건은 metadata 1KB 안이라 이 값이면 충분하다
MAX_ENROLL_BYTES = 1024

FORWARD_REQUEST_HEADERS = ('content-type', 'accept', 'mcp-session-id', 'mcp-protocol-version')
FORWARD_RESPONSE_HEADERS = ('content-type', 'mcp-session-id')

TOKEN_MESSAGES = {
    'TOKEN_MISSING': '사용자 토큰이 없습니다 (Authorization: Bearer 헤더)',
    'TOKEN_INVALID': '토큰이 맞지 않거나 폐기되었습니다. 관리자에게 새 등록 코드를 받으세요',
    'TOKEN_EXPIRED': '토큰이 만료되었습니다. 관리자에게 새 등록 코드를 받으세요',
}


def _now() -> datetime:
    return tokens.utc_now()


def _iso(value: datetime | None) -> str | None:
    return tokens.as_utc(value).isoformat() if value is not None else None


def create_app(session_factory, dbhub_url: str, dbhub_token: str, database: str,
               upstream: httpx.AsyncClient | None = None,
               log_api_url: str = 'http://log-api:8000/api/v1/logs',
               log_upstream: httpx.AsyncClient | None = None) -> FastAPI:
    app = FastAPI(title='Access Gate', docs_url=None, redoc_url=None, openapi_url=None)
    client = upstream or httpx.AsyncClient(timeout=60)
    log_client = log_upstream or httpx.AsyncClient(timeout=5)

    def unauthorized(reason: str, user: AgentUser | None = None) -> JSONResponse:
        body: dict = {'error': 'unauthorized', 'reason': reason, 'message': TOKEN_MESSAGES[reason]}
        if reason == 'TOKEN_EXPIRED' and user is not None:
            body['expires_at'] = _iso(user.token_expires_at)
        return JSONResponse(body, status_code=401, headers={'WWW-Authenticate': 'Bearer'})

    @app.get('/healthz')
    def healthz():
        return {'status': 'ok'}

    def check_token(db: Session, request: Request) -> tuple[AgentUser | None, str | None]:
        """Authorization 헤더의 사용자 토큰을 확인한다. 반환값은 (사용자, 실패 사유)이다.

        사유는 TOKEN_MISSING, TOKEN_INVALID, TOKEN_EXPIRED 중 하나다. 만료된 토큰은 사용자를 함께 돌려줘서
        만료 시각을 응답에 실을 수 있게 한다. 사유가 없으면 (사용자, None)이다.
        """
        header = request.headers.get('authorization', '')
        if not header.startswith('Bearer ') or not header[len('Bearer '):].strip():
            return None, 'TOKEN_MISSING'
        token = header[len('Bearer '):].strip()
        if not token.startswith(tokens.TOKEN_PREFIX):
            return None, 'TOKEN_INVALID'
        user = db.scalar(select(AgentUser).where(AgentUser.token_hash == tokens.hash_token(token)))
        if user is None or not tokens.token_matches(token, user.token_hash):
            return None, 'TOKEN_INVALID'
        if tokens.is_expired(user.token_expires_at, _now()):
            return user, 'TOKEN_EXPIRED'
        return user, None

    @app.api_route('/mcp', methods=['GET', 'POST', 'DELETE'])
    async def mcp(request: Request):
        with session_factory() as db:
            # 1. 사용자 토큰 확인
            user, reason = check_token(db, request)
            if reason:
                return unauthorized(reason, user)

            # 2. 정책 판단 (사용자·에이전트·대상 DB)
            agent_id = request.headers.get('x-agent-id', 'claude_code')
            # 아직 SQL을 분석하지 않으므로 DB 요청은 읽기로 판정한다 (PR C 전까지 임시).
            # 업무 DB 계정이 읽기 전용이라 이전 동작(허용 = 읽기만)과 같다. 기본값 identity를 쓰면 모두 허용되므로 쓰지 않는다.
            decision = policy_engine.check(db, PolicyCheckRequest(
                user_id=user.id, agent_id=agent_id, database=database,
                session_id=request.headers.get('mcp-session-id'), action='read',
            ))
            if decision.decision != 'ALLOW':
                return JSONResponse({'error': 'forbidden', 'reason': decision.reason},
                                    status_code=403)

        # 3. DBHub로 전달 (게이트 전용 토큰으로 바꿔 붙인다)
        headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_REQUEST_HEADERS}
        headers['authorization'] = f'Bearer {dbhub_token}'
        upstream_response = await client.request(
            request.method, dbhub_url, headers=headers, content=await request.body())
        response_headers = {k: v for k, v in upstream_response.headers.items()
                            if k.lower() in FORWARD_RESPONSE_HEADERS}
        return Response(content=upstream_response.content, status_code=upstream_response.status_code,
                        headers=response_headers)

    @app.get('/token')
    def token_status(request: Request):
        """토큰이 가리키는 사용자, 상태, 만료 시각을 돌려준다. 토큰 값은 돌려주지 않는다."""
        with session_factory() as db:
            user, reason = check_token(db, request)
            if reason:
                return unauthorized(reason, user)
            if not user.is_active:
                return JSONResponse({'error': 'forbidden', 'reason': 'USER_INACTIVE', 'user_id': user.id,
                                     'expires_at': _iso(user.token_expires_at)}, status_code=403)
            left = tokens.as_utc(user.token_expires_at) - _now()
            return {'user_id': user.id, 'status': 'active', 'expires_at': _iso(user.token_expires_at),
                    'days_left': max(0, left.days)}

    @app.post('/enroll')
    async def enroll(request: Request):
        """등록 코드를 토큰으로 바꾼다. 코드는 1회용이고 10분 안에만 쓸 수 있다."""
        body = await request.body()
        if len(body) > MAX_ENROLL_BYTES:
            return JSONResponse({'error': 'payload_too_large'}, status_code=413)
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.startswith(tokens.ENROLL_CODE_PREFIX):
            return JSONResponse({'error': 'validation_error', 'message': 'code 필드가 필요합니다'},
                                status_code=422)

        now = _now()
        with session_factory() as db:
            row = db.scalar(select(EnrollmentCode).where(EnrollmentCode.code_hash == tokens.hash_token(code)))
            if row is None or row.used_at is not None:
                return JSONResponse({'error': 'unauthorized', 'reason': 'ENROLL_CODE_INVALID',
                                     'message': '등록 코드가 잘못되었거나 이미 쓰였습니다. 관리자에게 새 코드를 받으세요'},
                                    status_code=401)
            if tokens.as_utc(row.expires_at) <= now:
                return JSONResponse({'error': 'unauthorized', 'reason': 'ENROLL_CODE_EXPIRED',
                                     'message': '등록 코드가 만료되었습니다 (10분). 관리자에게 새 코드를 받으세요'},
                                    status_code=401)
            user = db.get(AgentUser, row.user_id)
            if user is None or not user.is_active:
                return JSONResponse({'error': 'forbidden', 'reason': 'USER_INACTIVE'}, status_code=403)

            # 같은 코드를 동시에 두 번 쓰지 못하도록, 아직 쓰지 않은 코드일 때만 표시한다
            claimed = db.execute(
                update(EnrollmentCode)
                .where(EnrollmentCode.id == row.id, EnrollmentCode.used_at.is_(None))
                .values(used_at=now)
                .execution_options(synchronize_session=False)
            ).rowcount
            if claimed != 1:
                return JSONResponse({'error': 'unauthorized', 'reason': 'ENROLL_CODE_INVALID',
                                     'message': '등록 코드가 잘못되었거나 이미 쓰였습니다. 관리자에게 새 코드를 받으세요'},
                                    status_code=401)

            token = tokens.generate_token()
            user.token_hash = tokens.hash_token(token)
            user.token_expires_at = now + timedelta(days=row.token_days)
            db.commit()
            return JSONResponse({'token': token, 'user_id': user.id, 'expires_at': _iso(user.token_expires_at)},
                                status_code=201)

    @app.post('/logs')
    async def logs(request: Request):
        # 1. 사용자 토큰 확인 (정책 판단은 하지 않는다)
        with session_factory() as db:
            user, reason = check_token(db, request)
            if reason:
                return unauthorized(reason, user)
            if not user.is_active:
                return JSONResponse({'error': 'forbidden', 'reason': 'USER_INACTIVE'}, status_code=403)
            user_id = user.id

        # 2. 크기 제한 후 JSON 객체인지 확인
        body = await request.body()
        if len(body) > MAX_LOG_BYTES:
            return JSONResponse({'error': 'payload_too_large'}, status_code=413)
        try:
            event = json.loads(body)
        except ValueError:
            return JSONResponse({'error': 'invalid_json'}, status_code=422)
        if not isinstance(event, dict):
            return JSONResponse({'error': 'invalid_json'}, status_code=422)

        # 3. 사용자 ID는 클라이언트가 보낸 값을 믿지 않고 토큰의 사용자로 바꾼다
        event['user_id'] = user_id
        try:
            upstream_response = await log_client.post(
                log_api_url, content=json.dumps(event).encode(), headers={'Content-Type': 'application/json'})
        except httpx.HTTPError:
            # 로그 API에 닿지 않으면 503. Gateway는 재시도 대상으로 보고 대기 파일을 남겨 둔다
            return JSONResponse({'error': 'log_api_unavailable'}, status_code=503)
        return Response(content=upstream_response.content, status_code=upstream_response.status_code,
                        headers={'content-type': upstream_response.headers.get('content-type', 'application/json')})

    return app
