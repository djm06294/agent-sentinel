"""정책 판단 (권한 고도화, 명세 A-5·A-6).

1. sql이 있으면 서버가 직접 분석한다 (정책 시험). 없으면 요청의 action·tables를 그대로 쓴다.
2. 사용자·에이전트·대상 서버를 확인한다 (사유 코드는 기존과 같다).
3. 쿼리 종류로 바로 차단할 것을 가린다 (권한 변경·COPY·기타·파싱 실패·구조 변경).
4. 테이블마다 덮는 정책 중 결정 정책을 골라 권한 수준을 비교한다. 처음 막힌 테이블에서 멈춘다.
5. 모두 통과하면 허용한다. 쓰기가 있으면 rw 연결, 아니면 ro 연결로 보낼 곳을 정한다.

결정 정책 정렬: 우선순위가 작은 것 → 수준이 낮은 것 → id. 같은 숫자면 낮은 수준이 이긴다.
정책은 캐시하지 않는다. 정책을 바꾸면 다음 요청부터 바로 반영된다.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api import sql_analysis
from admin_api.config import get_settings
from admin_api.models import AccessPolicy, Agent, AgentUser, TargetServer
from admin_api.schemas import PolicyCheckRequest, PolicyCheckResponse, TableAccess

LEVEL_RANK = {'NO_ACCESS': 0, 'READ_ONLY': 1, 'READ_WRITE': 2, 'ADMIN': 3}
# 쿼리 종류가 요구하는 최소 권한 수준
REQUIRED = {'read': 'READ_ONLY', 'insert': 'READ_WRITE', 'update': 'READ_WRITE', 'delete': 'READ_WRITE',
            'ddl': 'ADMIN'}
WRITE_KINDS = {'insert', 'update', 'delete'}
KIND_NAMES = {'read': 'SELECT', 'insert': 'INSERT', 'update': 'UPDATE', 'delete': 'DELETE', 'ddl': 'DDL'}

# 항상 차단하는 종류 → 사유 코드와 설명
BLOCKED_ACTIONS = {
    'privilege': ('ACTION_NOT_ALLOWED', '권한 변경(GRANT 등)은 에이전트로 실행할 수 없습니다'),
    'copy': ('ACTION_NOT_ALLOWED', 'COPY 명령은 에이전트로 실행할 수 없습니다'),
    'other': ('ACTION_NOT_ALLOWED', '이 SQL 문장은 에이전트로 실행할 수 없습니다'),
}

MESSAGES = {
    'UNKNOWN_USER': '등록되지 않은 사용자입니다',
    'USER_INACTIVE': '사용자가 비활성 상태입니다',
    'USER_NOT_APPROVED': '관리자 승인을 기다리는 사용자입니다',
    'UNKNOWN_AGENT': '등록되지 않은 에이전트입니다',
    'AGENT_INACTIVE': '에이전트가 비활성 상태입니다',
    'AGENT_NOT_ASSIGNED': '이 사용자에게 허용되지 않은 에이전트입니다',
    'UNKNOWN_SERVER': '대상 DB를 찾을 수 없습니다',
    'SERVER_INACTIVE': '대상 DB가 비활성 상태입니다',
    'NO_MATCHING_POLICY': '이 DB에 적용되는 정책이 없습니다',
    'SQL_UNPARSABLE': 'SQL을 분석할 수 없어 차단했습니다',
    'DDL_DISABLED': '구조 변경(DDL)은 현재 지원하지 않습니다',
    'TABLE_NAME_UNSUPPORTED': '지원하지 않는 테이블 이름 형식입니다',
}


def covers(p: AccessPolicy, schema: str, table: str) -> bool:
    """정책이 이 테이블을 덮는지 (A-6)."""
    if not p.all_tables:
        return f'{schema}.{table}' in p.table_names
    return p.all_schemas or schema in p.schema_names


def matches(p: AccessPolicy, user: AgentUser, agent: Agent, server_ids: set[str]) -> bool:
    user_ok = p.all_users or user.id in p.user_ids or (user.department is not None
                                                       and user.department in p.departments)
    agent_ok = p.all_agents or agent.id in p.agent_ids
    server_ok = p.all_servers or bool(server_ids & set(p.server_ids))
    return p.is_active and user_ok and agent_ok and server_ok


def _order(p: AccessPolicy) -> tuple:
    return (p.priority, LEVEL_RANK[p.permission_level], str(p.id))


def check(db: Session, req: PolicyCheckRequest) -> PolicyCheckResponse:
    action = req.action
    tables = list(req.tables)
    if req.sql is not None:
        analysis = sql_analysis.analyze(req.sql)
        action = analysis.action
        tables = [TableAccess(table=t.table, kind=t.kind) for t in analysis.tables]

    def deny(reason: str, message: str | None = None, **extra) -> PolicyCheckResponse:
        return PolicyCheckResponse(decision='DENY', reason=reason, message=message or MESSAGES[reason],
                                   action=action, tables=tables, **extra)

    # 2. 사용자·에이전트·대상 서버
    user = db.get(AgentUser, req.user_id)
    if user is None:
        return deny('UNKNOWN_USER')
    if not user.is_active:
        return deny('USER_INACTIVE')
    if not user.is_approved:
        return deny('USER_NOT_APPROVED')
    agent = db.get(Agent, req.agent_id)
    if agent is None:
        return deny('UNKNOWN_AGENT')
    if not agent.is_active:
        return deny('AGENT_INACTIVE')
    if agent.id not in user.agent_ids:
        return deny('AGENT_NOT_ASSIGNED')

    if req.server_id is not None:
        servers = [s for s in [db.get(TargetServer, req.server_id)] if s is not None]
    else:
        servers = list(db.scalars(select(TargetServer).where(TargetServer.database == req.database)))
    if not servers:
        return deny('UNKNOWN_SERVER')
    active_ids = {s.id for s in servers if s.is_active}
    if not active_ids:
        return deny('SERVER_INACTIVE')

    def allow(**extra) -> PolicyCheckResponse:
        return PolicyCheckResponse(decision='ALLOW', action=action, tables=tables, **extra)

    # 3. SQL 없는 요청(initialize 등)은 사용자·에이전트·서버 확인으로 끝낸다
    if action == 'identity':
        return allow()
    if action in BLOCKED_ACTIONS:
        reason, message = BLOCKED_ACTIONS[action]
        return deny(reason, message)
    if action == 'unknown':
        return deny('SQL_UNPARSABLE')
    if action == 'ddl' and not get_settings().policy_allow_ddl:
        return deny('DDL_DISABLED')
    if any(t.table == sql_analysis.OTHER for t in tables):
        return deny('TABLE_NAME_UNSUPPORTED')

    candidates = [p for p in db.scalars(select(AccessPolicy).where(AccessPolicy.is_active))
                  if matches(p, user, agent, active_ids)]

    # 테이블 없는 읽기(SELECT 1, search_objects)는 정책 전체로 본다
    if not tables:
        if action not in ('read', 'search'):
            return deny('NO_MATCHING_POLICY')
        return _check_without_tables(candidates, action, deny, allow)

    return _check_tables(candidates, tables, deny, allow)


def _check_without_tables(candidates, action, deny, allow) -> PolicyCheckResponse:
    if not candidates:
        return deny('NO_MATCHING_POLICY')
    full = [p for p in candidates if p.all_schemas and p.all_tables]
    if full:
        top = min(full, key=_order)
        if top.permission_level == 'NO_ACCESS':
            return deny('TABLE_NO_ACCESS', f"이 DB의 테이블은 접근이 금지되어 있습니다 (정책 '{top.name}')",
                        policy_id=top.id, policy_name=top.name, granted_level='NO_ACCESS')
    granting = sorted((p for p in candidates if LEVEL_RANK[p.permission_level] >= LEVEL_RANK['READ_ONLY']),
                      key=_order)
    if not granting:
        return deny('NO_MATCHING_POLICY')
    chosen = granting[0]
    return allow(route='ro', policy_id=chosen.id, policy_name=chosen.name,
                 granted_level=chosen.permission_level)


def _check_tables(candidates, tables, deny, allow) -> PolicyCheckResponse:
    route_rw = False
    chosen = None  # 가장 높은 수준이 필요했던 테이블의 결정 정책
    chosen_required = -1
    for access in sorted(tables, key=lambda t: t.table):
        schema, _, name = access.table.partition('.')
        covering = [p for p in candidates if covers(p, schema, name)]
        if not covering:
            return deny('TABLE_NOT_ALLOWED', f'{access.table} 테이블에 대한 정책이 없습니다', table=access.table)
        decision = min(covering, key=_order)
        if decision.permission_level == 'NO_ACCESS':
            return deny('TABLE_NO_ACCESS',
                        f"{access.table} 테이블은 접근이 금지되어 있습니다 (정책 '{decision.name}')",
                        table=access.table, policy_id=decision.id, policy_name=decision.name,
                        granted_level='NO_ACCESS')
        required = REQUIRED[access.kind]
        if LEVEL_RANK[decision.permission_level] < LEVEL_RANK[required]:
            return deny('INSUFFICIENT_PERMISSION',
                        f"{access.table} 테이블에 {KIND_NAMES[access.kind]} 권한이 없습니다. "
                        f"현재 권한: {decision.permission_level} (정책 '{decision.name}')",
                        table=access.table, policy_id=decision.id, policy_name=decision.name,
                        required_level=required, granted_level=decision.permission_level)
        if access.kind in WRITE_KINDS:
            route_rw = True
        if LEVEL_RANK[required] > chosen_required:
            chosen, chosen_required = decision, LEVEL_RANK[required]
    return allow(route='rw' if route_rw else 'ro', policy_id=chosen.id, policy_name=chosen.name,
                 granted_level=chosen.permission_level)
