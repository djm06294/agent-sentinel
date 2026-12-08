"""이상탐지 테스트용 합성 로그. 시각은 한국 시각으로 만든다."""
import itertools
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, insert, select
from sqlalchemy.engine import Connection

from app.db.models import AnomalyAlert, BehaviorLog
from app.detector.config import DetectorSettings

KST = timezone(timedelta(hours=9))
TODAY = date(2026, 12, 1)
_sequence = itertools.count()

# 적은 로그로 경계를 시험하도록 기준을 낮춘 설정. 운영 기본값은 test_detector_unit.py에서 확인한다.
CFG = DetectorSettings(
    _env_file=None, detector_interval_seconds=30, detect_timezone='Asia/Seoul', detect_baseline_days=14,
    detect_min_active_windows=3, detect_min_active_days=2, detect_call_fixed=6, detect_failure_fixed=3,
)


def at(days: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """TODAY에서 days일 떨어진 날(음수면 과거)의 한국 시각."""
    return datetime.combine(TODAY + timedelta(days=days), time(hour, minute, second), tzinfo=KST)


def finished_window(conn: Connection) -> datetime:
    """탐지기가 잴 수 있는, 이미 끝난 10분 구간의 시작 (한국 시각).
    usual_history가 다음 구간까지 쓰므로, 다음 구간이 자정을 넘는 23:50 구간은 피한다."""
    now = conn.scalar(select(func.now())).astimezone(timezone.utc)
    start = (now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0)
             - timedelta(minutes=40)).astimezone(KST)
    if (start.hour, start.minute) == (23, 50):
        start -= timedelta(minutes=10)
    return start


def add_logs(conn: Connection, start: datetime, n: int = 1, *, user: str = 'u1', agent: str = 'a1',
             status: str = 'success', error_code: str | None = None,
             step: timedelta = timedelta(seconds=5), received_at: datetime | None = None,
             tool: str = 'execute_sql', action: str = 'tool_call', metadata: dict | None = None) -> list[datetime]:
    """start부터 step 간격으로 n건. 반환값은 각 로그의 timestamp.
    action·metadata를 주지 않으면 SQL 분석이 없던 예전 Gateway의 로그와 같다."""
    if status != 'success' and error_code is None:
        error_code = 'TOOL_EXECUTION_FAILED' if status == 'failure' else 'NO_MATCHING_POLICY'
    rows = []
    for i in range(n):
        row = {'timestamp': start + i * step, 'user_id': user, 'agent_id': agent, 'session_id': 'test-session',
               'request_id': uuid4(), 'sequence_no': next(_sequence), 'tool_name': tool,
               'action': action, 'resource': 'mcp:dbhub', 'status': status, 'duration_ms': 10,
               'error_code': error_code, 'metadata': metadata or {}}
        if received_at is not None:
            row['received_at'] = received_at
        rows.append(row)
    conn.execute(insert(BehaviorLog), rows)
    return [row['timestamp'] for row in rows]


def sql(kind, nbytes, tables=(), *, returned=None, changed=None):
    """Gateway가 SQL을 분석해 남기는 action과 metadata (docs/GATEWAY_LOG_SPEC.md 2절). add_logs에 **로 넘긴다."""
    meta = {'transport': 'stdio', 'resource_type': 'table', 'request_bytes': nbytes}
    if tables:
        meta.update(tables=list(tables), table_count=len(tables))
    if returned is not None:
        meta['result_count'] = returned
    if changed is not None:
        meta['rows_affected'] = changed
    return {'action': kind, 'metadata': meta}


READ = sql('read', 100, ['orders'], returned=10)


def usual_history(conn: Connection, window: datetime, agent: str = 'a1', **log) -> None:
    """3–5일 전 같은 시각의 두 구간에 5건씩: 평소 구간 6개, 3일. 탐지기가 재는 48시간보다 앞이다."""
    for back in (3, 4, 5):
        for minutes in (0, 10):
            add_logs(conn, window - timedelta(days=back) + timedelta(minutes=minutes), 5, agent=agent, **log)


def add_alert(conn: Connection, start: datetime, *, user: str = 'u1', agent: str = 'a1',
              rule_id: str = 'BEHAVIOR_ANOMALY', status: str = 'open', minutes: int = 10, count: int = 2):
    """알림을 바로 넣는다. 반환값은 alert_id."""
    return conn.scalar(insert(AnomalyAlert).values(
        rule_id=rule_id, user_id=user, agent_id=agent, window_start=start,
        window_end=start + timedelta(minutes=minutes), event_count=count, threshold=1, baseline={},
        first_event_at=start, last_event_at=start, status=status,
        reviewed_at=None if status == 'open' else start,
    ).returning(AnomalyAlert.alert_id))
