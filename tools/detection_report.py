"""실사용 로그로 기준값을 조정하기 위한 리포트 (docs/ANOMALY_DETECTION.md 9절, D-07). 읽기만 한다.

    docker compose exec log-detector python tools/detection_report.py [--since YYYY-MM-DD] [--until YYYY-MM-DD]

1) 주체별 평소 행동: 10분 구간당 호출·실패 수의 분포와 활동 시간대
2) 지금 설정으로 계산한 기준 (기간 전체를 기준선으로 본 근사치)
3) 주체·날짜별 알림 수와 판정 상태. 목표(가안)는 정상 사용에서 주체당 하루 1건 이하다.

기간 기본값은 어제까지 14일(DETECT_TIMEZONE 기준 날짜)이다. 탐지기를 먼저 돌려 알림이 만들어져 있어야 3)이 채워진다.
"""
import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Connection  # noqa: E402

from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL, WINDOW_SQL  # noqa: E402
from app.detector.config import DetectorSettings  # noqa: E402
from app.detector.rules import BEHAVIOR_ANOMALY, CALL_SPIKE, FAILURE_SPIKE, UNUSUAL_HOUR, statistical_threshold  # noqa: E402
from app.detector.runner import make_engine  # noqa: E402

RULES = (CALL_SPIKE, FAILURE_SPIKE, UNUSUAL_HOUR, BEHAVIOR_ANOMALY)
TARGET_PER_DAY = 1

BOUNDS = """
    l.timestamp >= CAST(:since AS date)::timestamp AT TIME ZONE :tz
    AND l.timestamp < (CAST(:until AS date) + 1)::timestamp AT TIME ZONE :tz
"""

ACTIVITY_SQL = f"""
WITH logs AS (
    SELECT l.user_id, l.agent_id, l.timestamp, l.status, l.error_code, l.timestamp AT TIME ZONE :tz AS local_ts
    FROM behavior_logs l WHERE {ALLOWED_SQL} AND {BOUNDS}
), windows AS (
    SELECT l.user_id, l.agent_id, count(*) AS calls, count(*) FILTER (WHERE {FAILURE_SQL}) AS failures
    FROM logs l GROUP BY l.user_id, l.agent_id, {WINDOW_SQL}
), stats AS (
    SELECT user_id, agent_id, count(*) AS windows,
           avg(calls) AS call_mean, stddev_pop(calls) AS call_std,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY calls) AS call_p95, max(calls) AS call_max,
           avg(failures) AS failure_mean, stddev_pop(failures) AS failure_std, max(failures) AS failure_max
    FROM windows GROUP BY user_id, agent_id
), days AS (
    SELECT user_id, agent_id, count(DISTINCT local_ts::date) AS days,
           array_agg(DISTINCT extract(hour FROM local_ts)::int ORDER BY extract(hour FROM local_ts)::int) AS hours
    FROM logs GROUP BY user_id, agent_id
)
SELECT s.*, d.days, d.hours FROM stats s JOIN days d USING (user_id, agent_id) ORDER BY user_id, agent_id
"""

ALERTS_SQL = """
SELECT a.user_id, a.agent_id, (a.window_start AT TIME ZONE :tz)::date AS day, a.rule_id, a.status, count(*) AS n
FROM anomaly_alerts a
WHERE a.window_start >= CAST(:since AS date)::timestamp AT TIME ZONE :tz
  AND a.window_start < (CAST(:until AS date) + 1)::timestamp AT TIME ZONE :tz
GROUP BY 1, 2, 3, 4, 5 ORDER BY 1, 2, 3, 4, 5
"""


@dataclass
class Activity:
    windows: int
    days: int
    hours: list[int]
    call_mean: Decimal
    call_std: Decimal
    call_p95: float
    call_max: int
    failure_mean: Decimal
    failure_std: Decimal
    failure_max: int


@dataclass
class Report:
    since: date
    until: date
    activity: dict[tuple[str, str], Activity] = field(default_factory=dict)
    # (user, agent) → 날짜 → 항목 → 상태 → 건수
    alerts: dict[tuple[str, str], dict[date, dict[str, dict[str, int]]]] = field(default_factory=dict)


def collect(conn: Connection, since: date, until: date, tz: str) -> Report:
    params = {'since': since, 'until': until, 'tz': tz}
    report = Report(since, until)
    for row in conn.execute(text(ACTIVITY_SQL), params):
        report.activity[(row.user_id, row.agent_id)] = Activity(
            row.windows, row.days, list(row.hours), row.call_mean, row.call_std or Decimal(0),
            float(row.call_p95), row.call_max, row.failure_mean, row.failure_std or Decimal(0), row.failure_max)
    nested = lambda: defaultdict(lambda: defaultdict(dict))  # noqa: E731
    alerts = defaultdict(nested)
    for row in conn.execute(text(ALERTS_SQL), params):
        alerts[(row.user_id, row.agent_id)][row.day][row.rule_id][row.status] = row.n
    report.alerts = alerts
    return report


def _hours(hours: list[int]) -> str:
    return ','.join(f'{h:02d}' for h in hours)


def render(report: Report, cfg: DetectorSettings) -> str:
    lines = [f'기간 {report.since} ~ {report.until} ({cfg.detect_timezone}), 허용된 호출(success·failure)만',
             f'설정: 배수 {cfg.detect_sigma}, 호출 최소값 {cfg.detect_call_floor}·고정값 {cfg.detect_call_fixed}, '
             f'실패 최소값 {cfg.detect_failure_floor}·고정값 {cfg.detect_failure_fixed}, '
             f'기준선 조건 {cfg.detect_min_active_windows}구간·{cfg.detect_min_active_days}일', '',
             '[1] 주체별 평소 행동 (10분 구간당)']
    if not report.activity:
        lines.append('  기간 안에 허용된 호출이 없습니다.')
    for (user, agent), a in sorted(report.activity.items()):
        lines.append(f'  {user} / {agent}: 활동 {a.days}일·{a.windows}구간, 시간대 {_hours(a.hours)}')
        lines.append(f'    호출 평균 {a.call_mean:.1f} ± {a.call_std:.1f}, p95 {a.call_p95:.1f}, 최대 {a.call_max}'
                     f' | 실패 평균 {a.failure_mean:.2f} ± {a.failure_std:.2f}, 최대 {a.failure_max}')

    lines += ['', '[2] 지금 설정으로 계산한 기준 (기간 전체를 기준선으로 본 근사치)']
    for (user, agent), a in sorted(report.activity.items()):
        if a.windows < cfg.detect_min_active_windows or a.days < cfg.detect_min_active_days:
            lines.append(f'  {user} / {agent}: 기록 부족 → 고정 기준 (호출 {cfg.detect_call_fixed}, '
                         f'실패 {cfg.detect_failure_fixed}). 최대 구간 호출 {a.call_max}, 실패 {a.failure_max}')
            continue
        call = statistical_threshold(a.call_mean, a.call_std, cfg.detect_sigma, cfg.detect_call_floor)
        failure = statistical_threshold(a.failure_mean, a.failure_std, cfg.detect_sigma, cfg.detect_failure_floor)
        note = []
        if a.call_max >= call:
            note.append(f'최대 구간 호출 {a.call_max} ≥ 기준')
        if a.failure_max >= failure:
            note.append(f'최대 구간 실패 {a.failure_max} ≥ 기준')
        lines.append(f'  {user} / {agent}: 호출 기준 {call}, 실패 기준 {failure}'
                     + (f'  ← {", ".join(note)}' if note else ''))

    lines += ['', f'[3] 알림 수 (목표: 정상 사용에서 주체당 하루 {TARGET_PER_DAY}건 이하)']
    if not report.alerts:
        lines.append('  기간 안에 알림이 없습니다.')
    for (user, agent), by_day in sorted(report.alerts.items()):
        totals = []
        lines.append(f'  {user} / {agent}')
        for day, by_rule in sorted(by_day.items()):
            per_rule = {rule: sum(by_rule.get(rule, {}).values()) for rule in RULES}
            statuses = defaultdict(int)
            for counts in by_rule.values():
                for status, n in counts.items():
                    statuses[status] += n
            total = sum(per_rule.values())
            totals.append(total)
            flag = '  ← 목표 초과' if total > TARGET_PER_DAY else ''
            rules_text = ' '.join(f'{rule}={n}' for rule, n in per_rule.items() if n)
            status_text = ' '.join(f'{s}={statuses[s]}' for s in ('open', 'normal', 'suspicious') if statuses[s])
            lines.append(f'    {day}: {total}건 ({rules_text}) [{status_text}]{flag}')
        lines.append(f'    알림 난 날 {len(totals)}일, 하루 최대 {max(totals)}건')
    return '\n'.join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description='이상탐지 기준값 조정 리포트 (읽기 전용)')
    parser.add_argument('--since', type=date.fromisoformat)
    parser.add_argument('--until', type=date.fromisoformat, help='포함. 기본 어제')
    args = parser.parse_args()
    cfg = DetectorSettings()
    engine = make_engine()
    try:
        with engine.connect() as conn:
            today = conn.scalar(text('SELECT (now() AT TIME ZONE :tz)::date'), {'tz': cfg.detect_timezone})
            until = args.until or today - timedelta(days=1)
            since = args.since or until - timedelta(days=cfg.detect_baseline_days - 1)
            print(render(collect(conn, since, until, cfg.detect_timezone), cfg))
    finally:
        engine.dispose()
    return 0


if __name__ == '__main__':
    sys.exit(main())
