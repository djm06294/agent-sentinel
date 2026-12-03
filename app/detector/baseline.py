"""주체별 평소 행동(기준선) 계산 (docs/ANOMALY_DETECTION.md 3절).

기준선은 저장하지 않고 필요할 때 계산한다. 시간대 변환은 PostgreSQL에서 한다.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.detector.config import DetectorSettings

# 2계층이 보는 로그: 1계층을 통과해 DB까지 간 호출. denied는 보지 않는다.
ALLOWED_SQL = "l.status IN ('success', 'failure')"
# 실패로 세는 로그. Gateway가 응답을 못 받은 경우는 실제 결과를 모르므로 뺀다.
FAILURE_SQL = "l.status = 'failure' AND l.error_code NOT IN ('MCP_RESPONSE_TIMEOUT', 'MCP_SESSION_ENDED')"
# 10분 고정 구간의 시작 (UTC epoch 기준)
WINDOW_SQL = "date_bin(INTERVAL '10 minutes', l.timestamp, TIMESTAMPTZ '1970-01-01 00:00:00+00')"
WINDOW = timedelta(minutes=10)
# 기준선에서 뺄 알림 상태. normal로 판정된 구간은 평소 행동으로 넣는다.
EXCLUDED_SQL = "x.status IN ('open', 'suspicious')"

# 기준 기간의 로그. 통계 기준선과 학습 모델의 학습 데이터(model_cycle.py)가 같은 로그를 쓴다.
USUAL_LOGS_SQL = f"""
WITH bounds AS (
    SELECT (CAST(:day AS date) - CAST(:days AS integer))::timestamp AT TIME ZONE :tz AS start_at,
           CAST(:day AS date)::timestamp AT TIME ZONE :tz AS end_at
), logs AS (
    SELECT l.timestamp, l.status, l.error_code, l.tool_name, l.duration_ms, l.session_id,
           l.action, l.metadata AS meta, l.timestamp AT TIME ZONE :tz AS local_ts
    FROM behavior_logs l, bounds b
    WHERE l.user_id = :user_id AND l.agent_id = :agent_id
      AND l.timestamp >= b.start_at AND l.timestamp < b.end_at
      AND {ALLOWED_SQL}
      AND NOT EXISTS (
          SELECT 1 FROM anomaly_alerts x
          WHERE x.user_id = :user_id AND x.agent_id = :agent_id AND {EXCLUDED_SQL}
            AND l.timestamp >= x.window_start AND l.timestamp < x.window_end)
)
"""

BASELINE_SQL = f"""
{USUAL_LOGS_SQL}, windows AS (
    SELECT count(*) AS calls, count(*) FILTER (WHERE {FAILURE_SQL}) AS failures
    FROM logs l GROUP BY {WINDOW_SQL}
), hours AS (
    SELECT extract(hour FROM local_ts)::int AS hour, count(DISTINCT local_ts::date) AS days
    FROM logs GROUP BY 1
)
SELECT (SELECT count(*) FROM windows) AS active_windows,
       (SELECT count(DISTINCT local_ts::date) FROM logs) AS active_days,
       (SELECT avg(calls) FROM windows) AS call_mean,
       (SELECT stddev_pop(calls) FROM windows) AS call_std,
       (SELECT avg(failures) FROM windows) AS failure_mean,
       (SELECT stddev_pop(failures) FROM windows) AS failure_std,
       (SELECT coalesce(json_object_agg(hour, days), '{{}}') FROM hours) AS hour_days
"""


@dataclass(frozen=True)
class Baseline:
    period_start: date
    period_end: date
    active_windows: int
    active_days: int
    call_mean: Decimal
    call_std: Decimal
    failure_mean: Decimal
    failure_std: Decimal
    hour_days: Mapping[int, int]  # 시(0–23) → 그 시간대에 활동한 날 수
    sufficient: bool

    def summary(self) -> dict:
        return {'period_start': self.period_start.isoformat(), 'period_end': self.period_end.isoformat(),
                'active_windows': self.active_windows, 'active_days': self.active_days}


def compute_baseline(conn: Connection, user_id: str, agent_id: str, day: date,
                     cfg: DetectorSettings) -> Baseline:
    """day(현지 날짜)를 검사할 때 쓰는 기준선: 직전 detect_baseline_days일의 활동 구간."""
    row = conn.execute(text(BASELINE_SQL), {
        'user_id': user_id, 'agent_id': agent_id, 'day': day,
        'days': cfg.detect_baseline_days, 'tz': cfg.detect_timezone,
    }).one()
    zero = Decimal(0)
    return Baseline(
        period_start=day - timedelta(days=cfg.detect_baseline_days),
        period_end=day - timedelta(days=1),
        active_windows=row.active_windows,
        active_days=row.active_days,
        call_mean=row.call_mean or zero,
        call_std=row.call_std or zero,
        failure_mean=row.failure_mean or zero,
        failure_std=row.failure_std or zero,
        hour_days={int(hour): days for hour, days in row.hour_days.items()},
        sufficient=(row.active_windows >= cfg.detect_min_active_windows
                    and row.active_days >= cfg.detect_min_active_days),
    )
