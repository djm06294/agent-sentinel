"""평소 행동(기준 기간)의 로그를 고르는 조건 (docs/ANOMALY_DETECTION.md 3절).

평소 행동은 저장하지 않고 탐지할 때 이 조건으로 읽어 학습한다. 시간대 변환은 PostgreSQL에서 한다.
"""
from datetime import timedelta

# 2계층이 보는 로그: 1계층을 통과해 DB까지 간 호출. denied는 보지 않는다.
ALLOWED_SQL = "l.status IN ('success', 'failure')"
# 실패로 세는 로그. Gateway가 응답을 못 받은 경우는 실제 결과를 모르므로 뺀다.
FAILURE_SQL = "l.status = 'failure' AND l.error_code NOT IN ('MCP_RESPONSE_TIMEOUT', 'MCP_SESSION_ENDED')"
# 10분 고정 구간의 시작 (UTC epoch 기준)
WINDOW_SQL = "date_bin(INTERVAL '10 minutes', l.timestamp, TIMESTAMPTZ '1970-01-01 00:00:00+00')"
WINDOW = timedelta(minutes=10)
# 평소 행동에서 뺄 알림 상태. normal로 판정된 구간은 평소 행동으로 넣는다.
EXCLUDED_SQL = "x.status IN ('open', 'suspicious')"

# 기준 기간(:day 직전 :days일)의 로그. 학습 모델의 학습 데이터다(runner.py).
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
