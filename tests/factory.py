"""이상탐지 테스트용 합성 로그. 시각은 TODAY 기준 한국 시각으로 만든다."""
import itertools
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

from sqlalchemy import insert
from sqlalchemy.engine import Connection

from app.db.models import AnomalyAlert, BehaviorLog
from app.detector.config import DetectorSettings

KST = timezone(timedelta(hours=9))
TODAY = date(2026, 12, 1)
_sequence = itertools.count()

# 적은 로그로 경계를 시험하도록 기준을 낮춘 설정. 운영 기본값은 test_detector_rules.py에서 확인한다.
CFG = DetectorSettings(
    _env_file=None, detector_interval_seconds=30, detect_timezone='Asia/Seoul', detect_baseline_days=14,
    detect_min_active_windows=3, detect_min_active_days=2, detect_sigma=3,
    detect_call_floor=4, detect_call_fixed=6, detect_failure_floor=2, detect_failure_fixed=3,
    detect_hour_min_calls=2, ai_min_calls=5, ai_daily_limit=200,
)


def at(days: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """TODAY에서 days일 떨어진 날(음수면 과거)의 한국 시각."""
    return datetime.combine(TODAY + timedelta(days=days), time(hour, minute, second), tzinfo=KST)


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


def history(conn: Connection, days=(1, 2, 3), slots=((10, 0, 2), (10, 10, 2)), *,
            user: str = 'u1', agent: str = 'a1') -> None:
    """과거 days일마다 (시, 분, 건수) 구간에 성공 호출을 만든다."""
    for day in days:
        for hour, minute, n in slots:
            add_logs(conn, at(-day, hour, minute), n, user=user, agent=agent)


def add_alert(conn: Connection, start: datetime, *, user: str = 'u1', agent: str = 'a1',
              rule_id: str = 'CALL_SPIKE', status: str = 'open', minutes: int = 10, count: int = 2):
    """기준선 제외 시험용 알림. 반환값은 alert_id."""
    return conn.scalar(insert(AnomalyAlert).values(
        rule_id=rule_id, user_id=user, agent_id=agent, window_start=start,
        window_end=start + timedelta(minutes=minutes), event_count=count, threshold=1, baseline={},
        first_event_at=start, last_event_at=start, status=status,
        reviewed_at=None if status == 'open' else start,
    ).returning(AnomalyAlert.alert_id))
