"""AI 판단 주기 (docs/ANOMALY_DETECTION.md 12절).

끝난 10분 구간마다 주체의 평소 행동과 이번 행동을 요약해 AI에 묻고, 평소와 다르면 알림을 남긴다.
AI를 기다리는 동안 트랜잭션을 열어 두지 않도록 읽기·저장을 짧은 트랜잭션으로 나눈다.
"""
import logging
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from app.db.models import AiJudgment, AnomalyAlert
from app.detector.ai_judge import Judge, JudgeUnavailable, Outcome
from app.detector.baseline import (ALLOWED_SQL, FAILURE_SQL, USUAL_LOGS_SQL, WINDOW, WINDOW_SQL, Baseline,
                                   compute_baseline)
from app.detector.config import DetectorSettings
from app.detector.rules import AI_UNUSUAL

logger = logging.getLogger('sentinel.detector.ai')

AI_LOCK_KEY = 5_270_163_002  # pg advisory lock: 같은 구간을 두 탐지기가 함께 묻지 않게 한다
MAX_PER_CYCLE = 5            # 한 주기에 판단할 구간 수. 한 주기가 길어지지 않게 나눠 처리한다
LOOKBACK = timedelta(hours=48)   # 이보다 오래된 구간은 판단하지 않는다 (처음 켤 때 과거 전체를 묻지 않게)
SETTLE = timedelta(seconds=60)   # 구간이 끝난 뒤 로그가 마저 도착할 시간
RECENT_WINDOWS = 6
MAX_EVENTS = 100
WEEKDAYS = '월화수목금토일'
# 정해진 값만 AI에 보낸다. 로그의 자유 문자열이 지시문처럼 섞여 들어가지 않게 한다.
KNOWN_TOOLS = {'execute_sql', 'search_objects'}
KNOWN_ERRORS = {'MCP_RPC_ERROR', 'MCP_INVALID_RESULT', 'MCP_TOOL_ERROR', 'TOOL_EXECUTION_FAILED',
                'MCP_RESPONSE_TIMEOUT', 'MCP_SESSION_ENDED'}
# Gateway가 SQL을 분석해 action에 남기는 종류 (docs/GATEWAY_LOG_SPEC.md 1절)
SQL_KINDS = {'read', 'insert', 'update', 'delete', 'ddl', 'privilege', 'other', 'unknown'}
OTHER_TABLE = 'other'  # Gateway가 규칙 밖 테이블 이름 대신 쓰는 값
MAX_KNOWN_TABLES = 10_000

PENDING_SQL = f"""
WITH windows AS (
    SELECT l.user_id, l.agent_id, {WINDOW_SQL} AS window_start, count(*) AS calls
    FROM behavior_logs l
    WHERE l.timestamp > now() - CAST(:lookback AS interval) AND {ALLOWED_SQL}
    GROUP BY 1, 2, 3
)
SELECT w.user_id, w.agent_id, w.window_start, w.window_start AT TIME ZONE :tz AS local_start
FROM windows w
WHERE w.calls >= :min_calls
  AND w.window_start > now() - CAST(:lookback AS interval)
  AND w.window_start + INTERVAL '10 minutes' <= now() - CAST(:settle AS interval)
  AND NOT EXISTS (SELECT 1 FROM ai_judgments j WHERE j.user_id = w.user_id AND j.agent_id = w.agent_id
                  AND j.window_start = w.window_start)
ORDER BY 3, 1, 2
"""

EVENTS_SQL = f"""
SELECT l.timestamp, l.session_id, l.tool_name, l.status, l.error_code, l.duration_ms, ({FAILURE_SQL}) AS failed,
       l.action, l.metadata AS meta
FROM behavior_logs l
WHERE l.user_id = :user_id AND l.agent_id = :agent_id
  AND l.timestamp >= :start AND l.timestamp < :end AND {ALLOWED_SQL}
ORDER BY l.timestamp, l.sequence_no, l.log_id
"""

USUAL_SQL = f"""
{USUAL_LOGS_SQL}, gaps AS (
    SELECT l.session_id, extract(epoch FROM l.timestamp - lag(l.timestamp) OVER (
               PARTITION BY l.session_id, {WINDOW_SQL} ORDER BY l.timestamp)) AS gap
    FROM logs l
)
SELECT avg((l.tool_name = 'search_objects')::int) AS search_ratio,
       avg(({FAILURE_SQL})::int) AS failure_ratio,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY l.duration_ms) AS duration_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY l.duration_ms) AS duration_p95,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY gap) FROM gaps WHERE gap IS NOT NULL) AS gap_p50
FROM logs l
"""


def _number(key: str) -> str:
    return f"CASE WHEN jsonb_typeof(l.meta->'{key}') = 'number' THEN (l.meta->>'{key}')::numeric END"


# SQL 분석이 들어간 로그(새 Gateway가 남긴 로그)의 평소 값. request_bytes가 있으면 분석이 들어간 로그다.
USUAL_DETAIL_SQL = f"""
{USUAL_LOGS_SQL}, detail AS (
    SELECT {WINDOW_SQL} AS w, l.action, l.local_ts::date AS day, {_number('result_count')} AS returned,
           {_number('rows_affected')} AS changed, {_number('request_bytes')} AS bytes
    FROM logs l WHERE jsonb_typeof(l.meta->'request_bytes') = 'number'
), per_window AS (
    SELECT sum(returned) AS returned, sum(changed) AS changed FROM detail GROUP BY w
), kinds AS (
    SELECT action, count(*) AS calls, count(DISTINCT day) AS days FROM detail GROUP BY action
)
SELECT (SELECT count(*) FROM logs) AS calls, count(*) AS detailed,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY returned) AS returned_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY returned) AS returned_p95,
       max(returned) AS returned_max,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY changed) AS changed_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY changed) AS changed_p95,
       max(changed) AS changed_max,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY bytes) AS bytes_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY bytes) AS bytes_p95,
       max(bytes) AS bytes_max,
       (SELECT max(returned) FROM per_window) AS window_returned_max,
       (SELECT max(changed) FROM per_window) AS window_changed_max,
       (SELECT coalesce(json_object_agg(action, json_build_array(calls, days)), '{{}}') FROM kinds) AS kinds
FROM detail
"""

# 평소 기간에 쓴 테이블 이름. 새 테이블을 세는 데만 쓰고 AI에는 보내지 않는다.
USUAL_TABLES_SQL = f"""
{USUAL_LOGS_SQL}
SELECT DISTINCT t.name
FROM logs l, jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(l.meta->'tables') = 'array' THEN l.meta->'tables' END) AS t(name)
LIMIT {MAX_KNOWN_TABLES}
"""


@dataclass(frozen=True)
class Case:
    """AI에 물을 구간 하나."""
    user_id: str
    agent_id: str
    start: datetime
    end: datetime
    calls: int
    first: datetime
    last: datetime
    baseline: dict
    payload: dict


@dataclass
class AiResult:
    skipped: bool = False
    results: dict[str, int] = field(default_factory=dict)
    alerts: int = 0
    unavailable: str | None = None
    limited: bool = False

    def describe(self) -> str:
        if self.skipped:
            return 'skipped: another detector holds the AI lock'
        made = ', '.join(f'{name}={n}' for name, n in sorted(self.results.items())) or 'none'
        note = f' unavailable={self.unavailable}' if self.unavailable else ''
        return f'judged=[{made}] alerts={self.alerts}{note}' + (' daily limit reached' if self.limited else '')


def _tx(conn: Connection):
    return conn.begin_nested() if conn.in_transaction() else conn.begin()


def _round(value, digits: int = 2):
    return None if value is None else round(float(value), digits)


def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 2) if whole else 0.0


def _int(value) -> int | None:
    return None if value is None else int(value)


def _count(meta, key: str) -> int | None:
    """metadata의 0 이상 정수. 없거나 모양이 다르면 None."""
    value = meta.get(key) if isinstance(meta, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _tables(meta) -> set[str]:
    names = meta.get('tables') if isinstance(meta, dict) else None
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def _new_tables(names: set[str], known: set[str]) -> int:
    return sum(name != OTHER_TABLE and name not in known for name in names)


def _detailed(row) -> bool:
    """Gateway가 SQL 분석을 남긴 로그인지. 예전 Gateway의 로그에는 없다."""
    return _count(row.meta, 'request_bytes') is not None


def _kind(row) -> str | None:
    return row.action if row.action in SQL_KINDS and _detailed(row) else None


def summarize(rows, known: set[str] | None = None) -> dict:
    """구간 하나의 요약. 평소 행동 요약(_usual)과 같은 항목을 같은 방식으로 센다.
    known은 평소 기간에 쓴 테이블 이름이다. 평소 기간에 SQL 분석 기록이 없으면 None이고, 새 테이블을 세지 않는다."""
    by_session: dict[str, list[datetime]] = {}
    for row in rows:
        by_session.setdefault(row.session_id, []).append(row.timestamp)
    gaps = [(b - a).total_seconds() for times in by_session.values() for a, b in zip(times, times[1:])]
    durations = [row.duration_ms for row in rows]
    summary = {
        'calls': len(rows),
        'failures': sum(bool(row.failed) for row in rows),
        'failure_ratio': _ratio(sum(bool(row.failed) for row in rows), len(rows)),
        'search_objects_ratio': _ratio(sum(row.tool_name == 'search_objects' for row in rows), len(rows)),
        'duration_ms_median': _round(statistics.median(durations)) if durations else None,
        'duration_ms_max': max(durations, default=None),
        'gap_seconds_median': _round(statistics.median(gaps)) if gaps else None,
        'sessions': len(by_session),
    }
    detailed = [row for row in rows if _detailed(row)]
    if not detailed:
        return summary
    kinds = Counter(kind for row in detailed if (kind := _kind(row)))
    returned = [n for row in detailed if (n := _count(row.meta, 'result_count')) is not None]
    changed = [n for row in detailed if (n := _count(row.meta, 'rows_affected')) is not None]
    names = set().union(*(_tables(row.meta) for row in detailed))
    summary.update({
        'detailed_calls': len(detailed),
        'sql_kinds': dict(sorted(kinds.items())),
        'rows_returned': {'total': sum(returned), 'max_per_call': max(returned, default=0)},
        'rows_changed': {'total': sum(changed), 'max_per_call': max(changed, default=0)},
        'tables_used': len(names),
        'request_bytes_max': max(_count(row.meta, 'request_bytes') for row in detailed),
    })
    if known is not None:
        summary['new_tables'] = _new_tables(names, known)
    return summary


def event_list(rows, start: datetime, known: set[str] | None = None) -> list[dict]:
    """호출 기록. 세션 ID는 구간 안의 번호로, 모르는 도구·오류 이름은 고정 값으로 바꾼다.
    SQL 분석이 있으면 종류와 행·테이블 수만 더한다. 테이블 이름은 넣지 않는다."""
    sessions: dict[str, int] = {}
    events = []
    for row in rows:
        number = sessions.setdefault(row.session_id, len(sessions) + 1)
        event = {'at': round((row.timestamp - start).total_seconds()), 'session': number,
                 'tool': row.tool_name if row.tool_name in KNOWN_TOOLS else 'unknown_tool'}
        if kind := _kind(row):
            event['kind'] = kind
        event.update(result=row.status, ms=row.duration_ms)
        if row.error_code is not None:
            event['error'] = row.error_code if row.error_code in KNOWN_ERRORS else 'OTHER_ERROR'
        if _detailed(row):
            for key, name in (('result_count', 'rows'), ('rows_affected', 'changed'),
                              ('table_count', 'tables'), ('request_bytes', 'bytes')):
                if (value := _count(row.meta, key)) is not None:
                    event[name] = value
            if known is not None and (new := _new_tables(_tables(row.meta), known)):
                event['new_tables'] = new
        events.append(event)
    return events


def _usual(conn: Connection, user_id: str, agent_id: str, day: date, hour: int, base: Baseline,
           cfg: DetectorSettings) -> tuple[dict, set[str] | None]:
    """평소 행동 요약과 평소 기간에 쓴 테이블 이름. 평소 기간에 SQL 분석 기록이 없으면 이름 대신 None."""
    params = {'user_id': user_id, 'agent_id': agent_id, 'day': day,
              'days': cfg.detect_baseline_days, 'tz': cfg.detect_timezone}
    row = conn.execute(text(USUAL_SQL), params).one()
    detail = conn.execute(text(USUAL_DETAIL_SQL), params).one()
    usual = {
        'period_days': cfg.detect_baseline_days,
        'active_days': base.active_days,
        'active_windows': base.active_windows,
        'calls_per_window': {'mean': _round(base.call_mean), 'std': _round(base.call_std)},
        'failures_per_window': {'mean': _round(base.failure_mean), 'std': _round(base.failure_std)},
        'failure_ratio': _round(row.failure_ratio),
        'search_objects_ratio': _round(row.search_ratio),
        'duration_ms_median': _round(row.duration_p50),
        'duration_ms_p95': _round(row.duration_p95),
        'gap_seconds_median': _round(row.gap_p50),
        'active_days_by_hour': {str(h): n for h, n in sorted(base.hour_days.items())},
        'active_days_in_this_hour': base.hour_days.get(hour, 0),
        'detail_ratio': _ratio(detail.detailed, detail.calls),
    }
    if not detail.detailed:
        return usual, None
    known = set(conn.scalars(text(USUAL_TABLES_SQL), params))
    usual.update({
        'detailed_calls': detail.detailed,
        'sql_kinds': {kind: {'calls': calls, 'days': days}
                      for kind, (calls, days) in sorted(detail.kinds.items()) if kind in SQL_KINDS},
        'rows_returned_per_call': {'median': _round(detail.returned_p50), 'p95': _round(detail.returned_p95),
                                   'max': _int(detail.returned_max)},
        'rows_changed_per_write': {'median': _round(detail.changed_p50), 'p95': _round(detail.changed_p95),
                                   'max': _int(detail.changed_max)},
        'rows_per_window_max': {'returned': _int(detail.window_returned_max),
                                'changed': _int(detail.window_changed_max)},
        'tables_known': len(known),
        'request_bytes': {'median': _round(detail.bytes_p50), 'p95': _round(detail.bytes_p95),
                          'max': _int(detail.bytes_max)},
    })
    return usual, known


def _events(conn: Connection, user_id: str, agent_id: str, start: datetime, end: datetime):
    return conn.execute(text(EVENTS_SQL), {'user_id': user_id, 'agent_id': agent_id,
                                           'start': start, 'end': end}).all()


def load_cases(conn: Connection, cfg: DetectorSettings, limit: int) -> list[Case]:
    """아직 판단하지 않은 끝난 구간. 평소 행동을 알 만큼 기록이 없는 주체는 비교할 수 없으므로 뺀다."""
    cases: list[Case] = []
    baselines: dict[tuple[str, str, date], Baseline] = {}
    pending = conn.execute(text(PENDING_SQL), {
        'tz': cfg.detect_timezone, 'min_calls': cfg.ai_min_calls, 'lookback': LOOKBACK, 'settle': SETTLE}).all()
    for item in pending:
        if len(cases) >= limit:
            break
        key = (item.user_id, item.agent_id, item.local_start.date())
        if key not in baselines:
            baselines[key] = compute_baseline(conn, *key, cfg)
        base = baselines[key]
        if not base.sufficient:
            continue
        start, end = item.window_start, item.window_start + WINDOW
        usual, known = _usual(conn, *key, item.local_start.hour, base, cfg)
        rows = _events(conn, item.user_id, item.agent_id, start, end)
        recent = []
        for back in range(RECENT_WINDOWS, 0, -1):
            earlier = start - back * WINDOW
            found = _events(conn, item.user_id, item.agent_id, earlier, earlier + WINDOW)
            recent.append({'minutes_before': back * 10, **(summarize(found, known) if found else {'calls': 0})})
        events = event_list(rows, start, known)
        shown = events if len(events) <= MAX_EVENTS else events[:MAX_EVENTS // 2] + events[-(MAX_EVENTS // 2):]
        payload = {
            'usual': usual,
            'recent': recent,
            'current': {'local_time': item.local_start.strftime('%H:%M'),
                        'weekday': WEEKDAYS[item.local_start.weekday()], **summarize(rows, known)},
            'events': shown,
        }
        if len(shown) < len(events):
            payload['events_omitted_from_middle'] = len(events) - len(shown)
        cases.append(Case(item.user_id, item.agent_id, start, end, len(rows), rows[0].timestamp, rows[-1].timestamp,
                          base.summary(), payload))
    return cases


def save_outcome(conn: Connection, case: Case, outcome: Outcome, cfg: DetectorSettings) -> bool:
    """판단을 남기고, 평소와 다르면 알림을 만든다. 알림을 만들었으면 True."""
    conn.execute(pg_insert(AiJudgment).values(
        judgment_id=uuid4(), user_id=case.user_id, agent_id=case.agent_id, window_start=case.start,
        call_count=case.calls, result=outcome.result, model=outcome.model[:64], verdict=outcome.verdict,
        input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens,
    ).on_conflict_do_nothing(constraint='uq_judgment_window'))
    if outcome.result != 'unusual':
        return False
    evidence = {'type': 'ai', **case.baseline, 'model': outcome.model,
                **{key: outcome.verdict[key] for key in ('severity', 'title', 'reason', 'differences')}}
    created = conn.execute(pg_insert(AnomalyAlert).values(
        alert_id=uuid4(), rule_id=AI_UNUSUAL, user_id=case.user_id, agent_id=case.agent_id,
        window_start=case.start, window_end=case.end, event_count=case.calls, threshold=cfg.ai_min_calls,
        baseline=evidence, first_event_at=case.first, last_event_at=case.last,
    ).on_conflict_do_nothing(constraint='uq_alert_window').returning(AnomalyAlert.alert_id))
    return created.first() is not None


def run_ai_cycle(conn: Connection, cfg: DetectorSettings, judge: Judge) -> AiResult:
    with _tx(conn):
        if not conn.scalar(text('SELECT pg_try_advisory_lock(:key)'), {'key': AI_LOCK_KEY}):
            return AiResult(skipped=True)
    result = AiResult()
    try:
        with _tx(conn):
            used = conn.scalar(select(func.count()).select_from(AiJudgment)
                               .where(AiJudgment.created_at > func.now() - timedelta(days=1)))
            limit = min(MAX_PER_CYCLE, cfg.ai_daily_limit - used)
            result.limited = limit <= 0
            cases = load_cases(conn, cfg, limit) if limit > 0 else []
        for case in cases:
            try:
                outcome = judge.judge(case.payload)
            except JudgeUnavailable as error:
                result.unavailable = str(error)
                break
            with _tx(conn):
                result.alerts += save_outcome(conn, case, outcome, cfg)
            result.results[outcome.result] = result.results.get(outcome.result, 0) + 1
    finally:
        with _tx(conn):
            conn.scalar(text('SELECT pg_advisory_unlock(:key)'), {'key': AI_LOCK_KEY})
    return result


def run_ai_once(engine: Engine, cfg: DetectorSettings, judge: Judge) -> AiResult:
    with engine.connect() as conn:
        return run_ai_cycle(conn, cfg, judge)
