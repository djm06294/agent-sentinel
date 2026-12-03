"""탐지 주기 (docs/ANOMALY_DETECTION.md 5절).

한 주기는 한 트랜잭션이다. 새로 저장된 로그가 속한 구간만 골라 구간 전체를 다시 세고,
주체의 기준선과 비교해 anomaly_alerts에 넣거나 갱신한 뒤 체크포인트를 옮긴다.
"""
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import create_engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.models import AnomalyAlert, DetectorState
from app.detector import rules
from app.detector.ai_cycle import run_ai_once
from app.detector.ai_judge import ClaudeJudge, Judge, JudgeMisconfigured
from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL, WINDOW, WINDOW_SQL, Baseline, compute_baseline
from app.detector.config import DetectorSettings

logger = logging.getLogger('sentinel.detector')

LOCK_KEY = 5_270_163_001  # pg advisory lock: 탐지기가 둘 이상 돌아도 한 주기씩만 처리한다
STATE_NAME = 'default'
OVERLAP = timedelta(seconds=60)  # 늦게 커밋된 저장 트랜잭션을 놓치지 않기 위한 겹침
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
AI_PAUSE_SECONDS = 600  # 키·모델 설정 오류일 때 다시 시도하기까지

# 새로 저장된 로그가 속한 (주체, 10분 구간)과 (주체, 현지 1시간)
TOUCHED_SQL = f"""
SELECT l.user_id, l.agent_id,
       {WINDOW_SQL} AS window_start,
       ({WINDOW_SQL} AT TIME ZONE :tz)::date AS window_day,
       date_trunc('hour', l.timestamp, :tz) AS hour_start,
       (date_trunc('hour', l.timestamp, :tz) AT TIME ZONE :tz)::date AS hour_day,
       extract(hour FROM l.timestamp AT TIME ZONE :tz)::int AS local_hour,
       count(*) AS logs
FROM behavior_logs l
WHERE l.received_at > :lower AND l.received_at <= :upper AND {ALLOWED_SQL}
GROUP BY 1, 2, 3, 4, 5, 6, 7
"""

COUNTS_SQL = f"""
SELECT count(*) AS calls, min(l.timestamp) AS first_call, max(l.timestamp) AS last_call,
       count(*) FILTER (WHERE {FAILURE_SQL}) AS failures,
       min(l.timestamp) FILTER (WHERE {FAILURE_SQL}) AS first_failure,
       max(l.timestamp) FILTER (WHERE {FAILURE_SQL}) AS last_failure
FROM behavior_logs l
WHERE l.user_id = :user_id AND l.agent_id = :agent_id
  AND l.timestamp >= :start AND l.timestamp < :end AND {ALLOWED_SQL}
"""


@dataclass(frozen=True, order=True)
class Item:
    """검사할 구간. 시간순으로 처리해야 앞 날짜의 알림이 뒤 날짜의 기준선에 반영된다."""
    start: datetime
    kind: str  # 'window'(10분) 또는 'hour'(현지 1시간)
    user_id: str
    agent_id: str
    day: date  # 구간이 속한 현지 날짜
    hour: int = -1  # 'hour'일 때 현지 시


@dataclass
class CycleResult:
    skipped: bool = False
    logs: int = 0
    checked: int = 0
    created: int = 0
    updated: int = 0
    rules: dict[str, int] = field(default_factory=dict)  # 새로 만든 알림 수 (항목별)

    def describe(self) -> str:
        if self.skipped:
            return 'skipped: another detector holds the lock'
        made = ', '.join(f'{rule}={n}' for rule, n in sorted(self.rules.items())) or 'none'
        return (f'logs={self.logs} checked={self.checked} created={self.created} '
                f'updated={self.updated} new_by_rule=[{made}]')


def make_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=1, max_overflow=0,
                         connect_args={'connect_timeout': 3, 'options': '-c statement_timeout=30000'},
                         hide_parameters=True)


def check_timezone(engine: Engine, tz: str) -> None:
    with engine.connect() as conn:
        if not conn.scalar(text('SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :tz)'), {'tz': tz}):
            raise ValueError(f'Unknown DETECT_TIMEZONE: {tz}')


def _save(conn: Connection, rule_id: str, item: Item, end: datetime, count: int,
          first: datetime, last: datetime, evaluate: Callable[[], rules.Finding | None]) -> str | None:
    """이미 알림이 있으면 건수만 갱신하고(판정·기준값·근거는 유지), 없으면 평가해서 만든다."""
    alerts = AnomalyAlert.__table__
    existing = conn.execute(select(alerts.c.alert_id, alerts.c.event_count, alerts.c.first_event_at,
                                   alerts.c.last_event_at).where(
        alerts.c.rule_id == rule_id, alerts.c.user_id == item.user_id,
        alerts.c.agent_id == item.agent_id, alerts.c.window_start == item.start)).first()
    if existing is not None:
        if (existing.event_count, existing.first_event_at, existing.last_event_at) == (count, first, last):
            return None
        conn.execute(update(alerts).where(alerts.c.alert_id == existing.alert_id).values(
            event_count=count, first_event_at=first, last_event_at=last, updated_at=func.now()))
        return 'updated'
    finding = evaluate()
    if finding is None:
        return None
    conn.execute(insert(alerts).values(
        alert_id=uuid4(), rule_id=rule_id, user_id=item.user_id, agent_id=item.agent_id,
        window_start=item.start, window_end=end, event_count=count, threshold=finding.threshold,
        baseline=finding.baseline, first_event_at=first, last_event_at=last))
    return 'created'


def run_cycle(conn: Connection, cfg: DetectorSettings) -> CycleResult:
    """호출한 쪽이 트랜잭션을 관리한다. 실패하면 예외를 그대로 올려 롤백되게 한다."""
    if not conn.scalar(text('SELECT pg_try_advisory_xact_lock(:key)'), {'key': LOCK_KEY}):
        return CycleResult(skipped=True)
    upper = conn.scalar(text('SELECT now()'))
    checkpoint = conn.scalar(select(DetectorState.last_received_at).where(DetectorState.name == STATE_NAME))
    lower = checkpoint - OVERLAP if checkpoint is not None else EPOCH

    result = CycleResult()
    items: set[Item] = set()
    for row in conn.execute(text(TOUCHED_SQL), {'lower': lower, 'upper': upper, 'tz': cfg.detect_timezone}):
        result.logs += row.logs
        items.add(Item(row.window_start, 'window', row.user_id, row.agent_id, row.window_day))
        items.add(Item(row.hour_start, 'hour', row.user_id, row.agent_id, row.hour_day, row.local_hour))

    baselines: dict[tuple[str, str, date], Baseline] = {}

    def baseline(item: Item) -> Baseline:
        key = (item.user_id, item.agent_id, item.day)
        if key not in baselines:
            baselines[key] = compute_baseline(conn, item.user_id, item.agent_id, item.day, cfg)
        return baselines[key]

    def record(rule_id: str, outcome: str | None) -> None:
        if outcome == 'created':
            result.created += 1
            result.rules[rule_id] = result.rules.get(rule_id, 0) + 1
        elif outcome == 'updated':
            result.updated += 1

    for item in sorted(items):
        result.checked += 1
        end = item.start + (WINDOW if item.kind == 'window' else HOUR)
        c = conn.execute(text(COUNTS_SQL), {'user_id': item.user_id, 'agent_id': item.agent_id,
                                            'start': item.start, 'end': end}).one()
        if item.kind == 'window':
            record(rules.CALL_SPIKE, _save(conn, rules.CALL_SPIKE, item, end, c.calls, c.first_call, c.last_call,
                                           lambda: rules.call_spike(c.calls, baseline(item), cfg)))
            if c.failures:
                record(rules.FAILURE_SPIKE, _save(
                    conn, rules.FAILURE_SPIKE, item, end, c.failures, c.first_failure, c.last_failure,
                    lambda: rules.failure_spike(c.failures, baseline(item), cfg)))
        else:
            record(rules.UNUSUAL_HOUR, _save(
                conn, rules.UNUSUAL_HOUR, item, end, c.calls, c.first_call, c.last_call,
                lambda: rules.unusual_hour(c.calls, item.hour, baseline(item), cfg)))

    state = pg_insert(DetectorState).values(name=STATE_NAME, last_received_at=upper)
    conn.execute(state.on_conflict_do_update(index_elements=['name'], set_={
        'last_received_at': state.excluded.last_received_at, 'updated_at': func.now()}))
    return result


def run_once(engine: Engine, cfg: DetectorSettings) -> CycleResult:
    with engine.begin() as conn:
        return run_cycle(conn, cfg)


def run_ai_forever(engine: Engine, cfg: DetectorSettings, stop: threading.Event, judge: Judge | None = None) -> None:
    """AI가 평소 행동과 비교해 알림을 만든다. 이 모드에서는 기준값 탐지(run_once)를 돌리지 않는다."""
    logger.info('AI detector started: interval=%ss model=%s daily_limit=%s',
                cfg.detector_interval_seconds, cfg.ai_model, cfg.ai_daily_limit)
    while not stop.is_set():
        wait = cfg.detector_interval_seconds
        try:
            judge = judge or ClaudeJudge(cfg.ai_model)
            result = run_ai_once(engine, cfg, judge)
            if result.results or result.unavailable or result.limited:
                logger.info('AI cycle: %s', result.describe())
        except JudgeMisconfigured as error:
            wait = AI_PAUSE_SECONDS
            logger.error('AI request rejected (%s). Check ANTHROPIC_API_KEY, AI_MODEL and billing; retrying in %ss',
                         error, wait)
        except SQLAlchemyError:
            logger.exception('AI cycle failed; retrying next cycle')
        stop.wait(wait)
    logger.info('AI detector stopped')


def run_forever(engine: Engine, cfg: DetectorSettings, stop: threading.Event) -> None:
    logger.info('detector started: interval=%ss timezone=%s', cfg.detector_interval_seconds, cfg.detect_timezone)
    while not stop.is_set():
        try:
            result = run_once(engine, cfg)
            if result.created or result.updated or result.skipped:
                logger.info('cycle: %s', result.describe())
        except SQLAlchemyError:
            # 이 주기는 롤백됐다. 다음 주기에 같은 체크포인트부터 다시 처리한다.
            logger.exception('detection cycle failed; retrying next cycle')
        stop.wait(cfg.detector_interval_seconds)
    logger.info('detector stopped')
