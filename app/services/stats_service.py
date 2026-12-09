"""대시보드 통계 (docs/API_SPEC.md "대시보드 통계"). 날짜는 한국 시각 기준으로 나눈다."""
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas.stats import DailyCount, Stats, SubjectCount

TIMEZONE = 'Asia/Seoul'
TOP_LIMIT = 5

BOUNDS_SQL = """
WITH bounds AS (
    SELECT (now() AT TIME ZONE :tz)::date AS today,
           (((now() AT TIME ZONE :tz)::date - (:days - 1))::timestamp AT TIME ZONE :tz) AS start_at,
           ((now() AT TIME ZONE :tz)::date::timestamp AT TIME ZONE :tz) AS today_at
)
"""

DAILY_SQL = BOUNDS_SQL + """
SELECT (l.timestamp AT TIME ZONE :tz)::date AS day, l.status, count(*) AS n
FROM behavior_logs l, bounds b
WHERE l.timestamp >= b.start_at
GROUP BY 1, 2
"""

TODAY_SQL = BOUNDS_SQL + "SELECT today FROM bounds"

# column은 user_id 또는 agent_id만 들어온다 (코드에서 고정)
TOP_SQL = BOUNDS_SQL + """
SELECT l.{column} AS id, count(*) AS total, count(*) FILTER (WHERE l.status = 'denied') AS denied,
       count(*) FILTER (WHERE l.status = 'failure') AS failure
FROM behavior_logs l, bounds b
WHERE l.timestamp >= b.start_at
GROUP BY 1
ORDER BY total DESC, id
LIMIT :limit
"""

ALERTS_SQL = BOUNDS_SQL + """
SELECT count(*) FILTER (WHERE a.status = 'open') AS open,
       count(*) FILTER (WHERE a.created_at >= b.today_at) AS today
FROM anomaly_alerts a, bounds b
"""


def get_stats(db: Session, days: int) -> Stats:
    params = {'tz': TIMEZONE, 'days': days}
    today: date = db.execute(text(TODAY_SQL), params).scalar_one()
    counts: dict[date, dict[str, int]] = {}
    for row in db.execute(text(DAILY_SQL), params):
        counts.setdefault(row.day, {})[row.status] = row.n
    # 기록이 없는 날도 0으로 채워 날짜가 빠지지 않게 한다 (오래된 날부터)
    daily = [DailyCount(date=day, **counts.get(day, {}))
             for day in (today - timedelta(days=offset) for offset in range(days - 1, -1, -1))]

    def top(column: str) -> list[SubjectCount]:
        rows = db.execute(text(TOP_SQL.format(column=column)), {**params, 'limit': TOP_LIMIT})
        return [SubjectCount(id=r.id, total=r.total, failure=r.failure, denied=r.denied) for r in rows]

    alerts = db.execute(text(ALERTS_SQL), params).one()
    return Stats(timezone=TIMEZONE, days=days, today=daily[-1], daily=daily,
                 top_users=top('user_id'), top_agents=top('agent_id'),
                 open_alerts=alerts.open, alerts_today=alerts.today)
