"""정책 판단.

1. 사용자·에이전트·대상 서버가 없거나 비활성이면 DENY, 사용자에게 연결되지 않은 에이전트면 DENY
2. 활성 정책 중 사용자(또는 그 부서)·에이전트·대상 서버가 모두 맞는 것만 본다 ("전체"는 항상 맞음)
3. 그중 우선순위 숫자가 가장 작은 정책이 결과를 정한다. 같은 숫자에 허용·차단이 섞이면 DENY
4. 맞는 정책이 없으면 기본 DENY (화이트리스트)
"""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from admin_api.models import AccessPolicy, Agent, AgentUser, TargetServer
from admin_api.schemas import PolicyCheckRequest, PolicyCheckResponse


def matches(p: AccessPolicy, user: AgentUser, agent: Agent, server_ids: set[str]) -> bool:
    user_ok = p.all_users or user.id in p.user_ids or (user.department is not None
                                                       and user.department in p.departments)
    agent_ok = p.all_agents or agent.id in p.agent_ids
    server_ok = p.all_servers or bool(server_ids & set(p.server_ids))
    return p.is_active and user_ok and agent_ok and server_ok


def decide(policies: Iterable[AccessPolicy]) -> PolicyCheckResponse:
    # 같은 우선순위에서는 DENY가 앞에 오도록 정렬
    ordered = sorted(policies, key=lambda p: (p.priority, p.effect != 'DENY', str(p.id)))
    if not ordered:
        return deny('NO_MATCHING_POLICY')
    hit = ordered[0]
    return PolicyCheckResponse(decision=hit.effect, policy_id=hit.id,
                               reason='POLICY_DENY' if hit.effect == 'DENY' else None)


def deny(reason: str) -> PolicyCheckResponse:
    return PolicyCheckResponse(decision='DENY', reason=reason)


def check(db: Session, req: PolicyCheckRequest) -> PolicyCheckResponse:
    user = db.get(AgentUser, req.user_id)
    if user is None:
        return deny('UNKNOWN_USER')
    if not user.is_active:
        return deny('USER_INACTIVE')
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

    policies = db.scalars(select(AccessPolicy).where(AccessPolicy.is_active))
    return decide(p for p in policies if matches(p, user, agent, active_ids))
