"""MCP 요청의 권한 판정 (명세 PR C-1·C-2·C-3).

- tools/call의 execute_sql: 게이트가 SQL을 직접 분석하고, 쿼리 종류와 테이블로 판정한다. 허용되면 연결에 맞는
  DBHub 도구 이름(execute_sql_biz_ro / execute_sql_biz_rw)으로 바꿔서 보낸다.
- 차단: DBHub로 보내지 않고 도구 오류(isError)로 사유 코드·설명·테이블·정책 이름을 돌려준다.
  에이전트가 사유를 읽고 다음 행동을 정할 수 있어야 하기 때문이다.
- tools/list: DBHub가 연결마다 만든 도구 중 에이전트에게 보일 두 개만 남기고, 연결 접미어를 뗀다.
- 요청에 SQL이 없는 메서드(initialize 등)는 사용자·에이전트·서버만 확인한다 (identity).
"""
import json
import re
from dataclasses import dataclass

from admin_api import sql_analysis
from admin_api.schemas import TableAccess

AGENT_ID_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$')

# (에이전트에게 보이는 도구, 연결) → DBHub가 만든 실제 도구 이름 (docs/BUSINESS_DB_ACCESS.md, deploy/dbhub-entrypoint.sh)
TOOL_ROUTES = {
    ('execute_sql', 'ro'): 'execute_sql_biz_ro',
    ('execute_sql', 'rw'): 'execute_sql_biz_rw',
    ('search_objects', 'ro'): 'search_objects_biz_ro',
}
# DBHub 도구 이름 → 에이전트에게 보이는 이름. 나머지 도구는 목록에서 뺀다.
VISIBLE_TOOLS = {'execute_sql_biz_ro': 'execute_sql', 'search_objects_biz_ro': 'search_objects'}
# 이 사유는 사용자·에이전트·서버 확인에서 나온 것이므로 도구 오류가 아니라 HTTP 403으로 돌려준다
IDENTITY_REASONS = frozenset({'UNKNOWN_USER', 'USER_INACTIVE', 'USER_NOT_APPROVED', 'UNKNOWN_AGENT',
                              'AGENT_INACTIVE', 'AGENT_NOT_ASSIGNED', 'UNKNOWN_SERVER', 'SERVER_INACTIVE'})


class MessageError(Exception):
    """JSON-RPC 수준의 오류 (파싱 실패, 배치 배열)."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def agent_from_header(value: str | None) -> str:
    """X-Agent-Id가 없거나 규칙 밖이면 unknown_agent로 본다 (기본값 claude_code는 쓰지 않는다)."""
    return value if value and AGENT_ID_PATTERN.match(value) else 'unknown_agent'


def parse_message(body: bytes) -> dict | None:
    """본문을 JSON-RPC 메시지 하나로 읽는다. 본문이 없으면 None."""
    if not body.strip():
        return None
    try:
        value = json.loads(body)
    except ValueError:
        raise MessageError(-32700, 'Parse error')
    if isinstance(value, list):
        raise MessageError(-32600, 'batch not supported')
    if not isinstance(value, dict):
        raise MessageError(-32600, 'Invalid Request')
    return value


def rpc_error(request_id: object, code: int, message: str) -> dict:
    return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}


def denial_response(request_id: object, text: str, meta: dict) -> dict:
    """차단을 도구 오류로 돌려준다. SQL 원문은 넣지 않는다 (text와 meta는 서버가 만든 값만 쓴다)."""
    return {'jsonrpc': '2.0', 'id': request_id,
            'result': {'isError': True, 'content': [{'type': 'text', 'text': text}],
                       '_meta': {'agent-sentinel/denial': meta}}}


def denial_meta(decision, reason: str) -> dict:
    meta = {'reason': reason, 'action': decision.action, 'table': decision.table,
            'required_level': decision.required_level, 'granted_level': decision.granted_level,
            'policy_id': str(decision.policy_id) if decision.policy_id else None,
            'policy_name': decision.policy_name}
    return {key: value for key, value in meta.items() if value is not None}


def analyze_tool_call(name: object, arguments: object, default_schema: str):
    """도구 호출을 (action, tables)로 바꾼다. 알 수 없는 도구면 None."""
    if name == 'execute_sql':
        sql = arguments.get('sql') if isinstance(arguments, dict) else None
        analysis = sql_analysis.analyze(sql, default_schema)
        return analysis.action, [TableAccess(table=t.table, kind=t.kind) for t in analysis.tables]
    if name == 'search_objects':
        return 'search', []
    return None


def routed_name(name: str, route: str | None) -> str:
    """허용된 호출을 보낼 DBHub 도구 이름. search_objects는 항상 읽기 연결을 쓴다."""
    if (name, route) in TOOL_ROUTES:
        return TOOL_ROUTES[(name, route)]
    return TOOL_ROUTES[(name, 'ro')]


def rewrite_request(message: dict, new_name: str) -> bytes:
    """도구 이름만 바꾸고 나머지 인자는 그대로 둔다."""
    message['params']['name'] = new_name
    return json.dumps(message, ensure_ascii=False).encode('utf-8')


def _rewrite_tools(value: object) -> object:
    result = value.get('result') if isinstance(value, dict) else None
    if isinstance(result, dict) and isinstance(result.get('tools'), list):
        tools = [{**tool, 'name': VISIBLE_TOOLS[tool['name']]} for tool in result['tools']
                 if isinstance(tool, dict) and tool.get('name') in VISIBLE_TOOLS]
        result['tools'] = tools
    return value


def rewrite_tools_list(text: str, event_stream: bool) -> str:
    """tools/list 응답의 도구 목록을 바꾼다. SSE면 data: 줄마다 바꾼다. 해석할 수 없으면 그대로 둔다."""
    try:
        if not event_stream:
            return json.dumps(_rewrite_tools(json.loads(text)), ensure_ascii=False)
        lines = []
        for line in text.split('\n'):
            if line.startswith('data:'):
                payload = line[5:].lstrip(' ')
                try:
                    line = 'data: ' + json.dumps(_rewrite_tools(json.loads(payload)), ensure_ascii=False)
                except ValueError:
                    pass
            lines.append(line)
        return '\n'.join(lines)
    except ValueError:
        return text
