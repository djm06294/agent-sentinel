"""접근 게이트: DBHub 앞에 서서 모든 MCP 요청을 검사한 뒤 DBHub로 넘긴다.

요청 순서 (docs/BUSINESS_DB_ACCESS.md 5절)
1. Authorization 헤더의 사용자 토큰을 확인한다 (없거나 틀리거나 폐기되었으면 401)
2. 사용자·에이전트·대상 DB로 정책을 판단한다 (admin_api.policy_engine 재사용, 거부면 403)
3. 통과한 요청만 DBHub /mcp로 전달한다. DBHub에는 게이트 전용 토큰을 붙인다.

알려진 한계 (다음 단계에서 해결)
- 응답은 전부 받아서 한 번에 돌려준다. MCP 스트리밍(SSE) 응답도 이 방식으로 전달되므로 큰 결과는 느릴 수 있다.
- 에이전트 종류는 X-Agent-Id 헤더로 받는다. 사용자 토큰으로는 에이전트를 증명하지 않는다.
"""
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api import policy_engine, tokens
from admin_api.models import AgentUser
from admin_api.schemas import PolicyCheckRequest

FORWARD_REQUEST_HEADERS = ('content-type', 'accept', 'mcp-session-id', 'mcp-protocol-version')
FORWARD_RESPONSE_HEADERS = ('content-type', 'mcp-session-id')


def create_app(session_factory, dbhub_url: str, dbhub_token: str, database: str,
               upstream: httpx.AsyncClient | None = None) -> FastAPI:
    app = FastAPI(title='Access Gate', docs_url=None, redoc_url=None, openapi_url=None)
    client = upstream or httpx.AsyncClient(timeout=60)

    def unauthorized(message: str) -> JSONResponse:
        return JSONResponse({'error': 'unauthorized', 'message': message}, status_code=401,
                            headers={'WWW-Authenticate': 'Bearer'})

    @app.get('/healthz')
    def healthz():
        return {'status': 'ok'}

    @app.api_route('/mcp', methods=['GET', 'POST', 'DELETE'])
    async def mcp(request: Request):
        # 1. 사용자 토큰 확인
        header = request.headers.get('authorization', '')
        if not header.startswith('Bearer '):
            return unauthorized('Missing bearer token')
        token = header[len('Bearer '):].strip()
        if not token.startswith(tokens.TOKEN_PREFIX):
            return unauthorized('Invalid token')

        with session_factory() as db:
            user = db.scalar(select(AgentUser).where(AgentUser.token_hash == tokens.hash_token(token)))
            if user is None or not tokens.token_matches(token, user.token_hash):
                return unauthorized('Invalid token')

            # 2. 정책 판단 (사용자·에이전트·대상 DB)
            agent_id = request.headers.get('x-agent-id', 'claude_code')
            decision = policy_engine.check(db, PolicyCheckRequest(
                user_id=user.id, agent_id=agent_id, database=database,
                session_id=request.headers.get('mcp-session-id'),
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

    return app
