"""이상탐지 주기 (docs/ANOMALY_DETECTION.md 4·5절).

끝난 10분 구간마다 주체(사용자·에이전트)의 직전 기준 기간(기본 14일) 구간들로 평소 행동 모델을 학습하고,
이번 구간이 평소에서 얼마나 벗어났는지 잰다. 벗어났으면 BEHAVIOR_ANOMALY 알림을 만든다.
평소 기록이 모자란 주체(새 사용자·에이전트)는 모델 대신 고정 기준(호출 수·실패 수)으로 극단적인 경우만 잡는다.

한 주기는 한 트랜잭션이다. 잰 결과는 window_scores에 남겨 같은 구간을 다시 재지 않고, 늦게 온 로그로
호출 수가 바뀌면 다시 잰다. 모델은 저장하지 않고 주기마다 필요한 주체·날짜만 학습한다(주체·날짜별 캐시).
"""
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import create_engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.models import AnomalyAlert, WindowScore
from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL, USUAL_LOGS_SQL, WINDOW, WINDOW_SQL
from app.detector.config import DetectorSettings
from app.detector.features import BASIC, FEATURES, Feature, Window, window_features
from app.detector.model import MODEL_NAME, BehaviorModel, Difference, Verdict, severity
from app.detector.rules import BEHAVIOR_ANOMALY

logger = logging.getLogger('sentinel.detector')

LOCK_KEY = 5_270_163_002        # pg advisory lock: 같은 구간을 두 탐지기가 함께 재지 않게 한다
MAX_PER_CYCLE = 200             # 한 주기에 잴 구간 수. 처음 켤 때 밀린 구간은 여러 주기에 나눠 잰다
SETTLE = timedelta(seconds=60)  # 구간이 끝난 뒤 로그가 마저 도착할 시간
SQL_SHARE = 0.8  # 평소 구간 중 이만큼 이상에 SQL 분석이 있어야 SQL 특징으로 학습한다

# 잴 구간: 끝났고, 아직 재지 않았거나 잰 뒤 호출 수가 바뀐(늦게 온 로그) 구간을 오래된 순으로
PENDING_SQL = f"""
WITH windows AS (
    SELECT l.user_id, l.agent_id, {WINDOW_SQL} AS window_start, count(*) AS calls
    FROM behavior_logs l
    WHERE l.timestamp > now() - CAST(:lookback AS interval) AND {ALLOWED_SQL}
    GROUP BY 1, 2, 3
)
SELECT w.user_id, w.agent_id, w.window_start, w.window_start AT TIME ZONE :tz AS local_start
FROM windows w
LEFT JOIN window_scores s
       ON s.user_id = w.user_id AND s.agent_id = w.agent_id AND s.window_start = w.window_start
WHERE w.window_start > now() - CAST(:lookback AS interval)
  AND w.window_start + INTERVAL '10 minutes' <= now() - CAST(:settle AS interval)
  AND (s.score_id IS NULL OR s.call_count <> w.calls)
ORDER BY 3, 1, 2
LIMIT :limit
"""

EVENTS_SQL = f"""
SELECT l.timestamp, l.tool_name, l.duration_ms, ({FAILURE_SQL}) AS failed, l.action, l.metadata AS meta
FROM behavior_logs l
WHERE l.user_id = :user_id AND l.agent_id = :agent_id
  AND l.timestamp >= :start AND l.timestamp < :end AND {ALLOWED_SQL}
ORDER BY l.timestamp, l.sequence_no, l.log_id
"""

# 학습 데이터: 기준 기간의 로그(알림이 열려 있거나 의심으로 판정된 구간은 빠진다)를 구간 순서대로
TRAIN_SQL = f"""
{USUAL_LOGS_SQL}
SELECT {WINDOW_SQL} AS window_start, {WINDOW_SQL} AT TIME ZONE :tz AS local_start,
       l.tool_name, l.duration_ms, ({FAILURE_SQL}) AS failed, l.action, l.meta
FROM logs l
ORDER BY 1, l.timestamp
"""


def _hour(local: datetime) -> float:
    return local.hour + local.minute / 60


@dataclass(frozen=True)
class History:
    """주체의 평소 구간들. windows는 (현지 날짜, 특징) 시간순, known은 평소에 쓴 테이블 이름."""
    windows: list[tuple[date, Window]]
    known: frozenset[str]

    @property
    def days(self) -> int:
        return len({day for day, _ in self.windows})


@dataclass(frozen=True)
class Trained:
    model: BehaviorModel
    featureset: str  # 'sql' 또는 'basic'
    active_windows: int
    active_days: int


@dataclass
class CycleResult:
    skipped: bool = False
    scored: dict[str, int] = field(default_factory=dict)  # 결과별 구간 수
    created: int = 0
    updated: int = 0

    def describe(self) -> str:
        if self.skipped:
            return 'skipped: another detector holds the lock'
        made = ', '.join(f'{name}={n}' for name, n in sorted(self.scored.items())) or 'none'
        return f'scored=[{made}] created={self.created} updated={self.updated}'


def make_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=1, max_overflow=0,
                         connect_args={'connect_timeout': 3, 'options': '-c statement_timeout=30000'},
                         hide_parameters=True)


def check_timezone(engine: Engine, tz: str) -> None:
    with engine.connect() as conn:
        if not conn.scalar(text('SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :tz)'), {'tz': tz}):
            raise ValueError(f'Unknown DETECT_TIMEZONE: {tz}')


def load_history(conn: Connection, user_id: str, agent_id: str, day: date, cfg: DetectorSettings) -> History:
    """day(현지 날짜)를 검사할 때 학습에 쓸 평소 구간. 새 테이블 수는 시간순으로 센다.
    첫날 쓴 테이블은 이미 아는 것으로 두어, 기록 시작일에 모든 테이블이 '처음'으로 잡히지 않게 한다."""
    rows = conn.execute(text(TRAIN_SQL), {'user_id': user_id, 'agent_id': agent_id, 'day': day,
                                          'days': cfg.detect_baseline_days, 'tz': cfg.detect_timezone}).all()
    grouped: dict[datetime, list] = defaultdict(list)
    local: dict[datetime, datetime] = {}
    for row in rows:
        grouped[row.window_start].append(row)
        local[row.window_start] = row.local_start
    starts = sorted(grouped)
    known: set[str] = set()
    if starts:
        first_day = local[starts[0]].date()
        for start in starts:
            if local[start].date() == first_day:
                known |= window_features(grouped[start], 0, set()).tables
    windows = []
    for start in starts:
        window = window_features(grouped[start], _hour(local[start]), known)
        known |= window.tables
        windows.append((local[start].date(), window))
    return History(windows, frozenset(known))


def _sufficient(windows: list[tuple[date, Window]], cfg: DetectorSettings) -> bool:
    return (len(windows) >= max(2, cfg.detect_min_active_windows)
            and len({day for day, _ in windows}) >= cfg.detect_min_active_days)


def train(history: History, detailed: bool, cfg: DetectorSettings) -> Trained | None:
    """이번 구간에 SQL 분석이 있고 평소 구간 대부분에도 있으면 SQL 특징까지, 아니면 기본 특징으로 학습한다.
    평소 기록이 모자라면 None."""
    choices: list[tuple[str, tuple[Feature, ...], list[tuple[date, Window]]]] = []
    if detailed:
        rich = [(day, w) for day, w in history.windows if w.detailed]
        if len(rich) >= SQL_SHARE * len(history.windows):
            choices.append(('sql', FEATURES, rich))
    choices.append(('basic', BASIC, history.windows))
    for name, features, windows in choices:
        if _sufficient(windows, cfg):
            model = BehaviorModel(features, [w.values for _, w in windows], trees=cfg.model_trees,
                                  samples=cfg.model_samples, quantile=cfg.model_quantile,
                                  outside_limit=cfg.model_outside_limit)
            return Trained(model, name, len(windows), len({day for day, _ in windows}))
    return None


def _period(day: date, cfg: DetectorSettings) -> dict:
    return {'period_start': (day - timedelta(days=cfg.detect_baseline_days)).isoformat(),
            'period_end': (day - timedelta(days=1)).isoformat()}


def model_evidence(verdict: Verdict, trained: Trained, day: date, cfg: DetectorSettings) -> dict:
    """학습 모델이 벗어났다고 본 구간의 알림 근거. 테이블 이름·SQL 원문은 넣지 않는다."""
    aspects = [d.aspect for d in verdict.differences]
    title = ('·'.join(aspects[:2]) + ' 평소와 다름') if aspects else '여러 값이 조금씩 평소와 다름'
    return {
        'type': 'model', **_period(day, cfg),
        'active_windows': trained.active_windows, 'active_days': trained.active_days,
        'model': MODEL_NAME, 'features': trained.featureset,
        'score': round(verdict.score, 2), 'threshold': round(verdict.threshold, 2),
        'isolation': round(verdict.isolation, 3), 'isolation_limit': round(verdict.isolation_limit, 3),
        'outside': round(verdict.outside, 2), 'outside_limit': verdict.outside_limit,
        'severity': verdict.severity, 'title': title,
        'reason': (f'평소 {trained.active_windows}개 구간으로 학습한 모델과 비교한 벗어남 점수 {verdict.score:.1f} '
                   f'(1을 넘으면 알림; 고립 점수 {verdict.isolation:.2f}/기준 {verdict.isolation_limit:.2f}, '
                   f'범위 밖 점수 {verdict.outside:.1f}/기준 {verdict.outside_limit:g}).'),
        'differences': [d.as_dict() for d in verdict.differences],
    }


def fixed_evidence(values: dict[str, float], history: History, day: date, cfg: DetectorSettings) -> dict | None:
    """평소 기록이 모자라 모델이 없을 때: 호출 수나 실패 수가 고정 기준 이상이면 알림 근거, 아니면 None.
    평소를 모르므로 시간대·SQL 종류 같은 다른 값은 보지 않는다."""
    limits = (('호출 수', values['calls'], cfg.detect_call_fixed),
              ('실패 수', values['failures'], cfg.detect_failure_fixed))
    over = [(label, int(value), limit) for label, value, limit in limits if value >= limit]
    if not over:
        return None
    windows = len(history.windows)
    return {
        'type': 'fixed', **_period(day, cfg),
        'active_windows': windows, 'active_days': history.days,
        'severity': severity(max(value / limit for _, value, limit in over)),
        'title': '·'.join(label for label, _, _ in over) + '가 고정 기준 이상',
        'reason': f'평소 기록이 모자라(활동 구간 {windows}개, {history.days}일) 학습 모델 대신 고정 기준과 비교.',
        'differences': [Difference(label, f'기준 {limit:,}건', f'{value:,}건').as_dict()
                        for label, value, limit in over],
    }


def save_alert(conn: Connection, user_id: str, agent_id: str, start: datetime, rows: list,
               baseline: dict | None) -> str | None:
    """이미 알림이 있으면 건수만 갱신하고(판정·근거는 유지), 없으면 baseline이 있을 때 만든다."""
    count, first, last = len(rows), rows[0].timestamp, rows[-1].timestamp
    alerts = AnomalyAlert.__table__
    existing = conn.execute(select(alerts.c.alert_id, alerts.c.event_count, alerts.c.first_event_at,
                                   alerts.c.last_event_at).where(
        alerts.c.rule_id == BEHAVIOR_ANOMALY, alerts.c.user_id == user_id,
        alerts.c.agent_id == agent_id, alerts.c.window_start == start)).first()
    if existing is not None:
        if (existing.event_count, existing.first_event_at, existing.last_event_at) == (count, first, last):
            return None
        conn.execute(update(alerts).where(alerts.c.alert_id == existing.alert_id).values(
            event_count=count, first_event_at=first, last_event_at=last, updated_at=func.now()))
        return 'updated'
    if baseline is None:
        return None
    # threshold 컬럼은 1로 둔다. 실제 기준은 baseline(모델의 알림 기준 또는 고정 기준)에 있다.
    conn.execute(insert(alerts).values(
        alert_id=uuid4(), rule_id=BEHAVIOR_ANOMALY, user_id=user_id, agent_id=agent_id,
        window_start=start, window_end=start + WINDOW, event_count=count, threshold=1,
        baseline=baseline, first_event_at=first, last_event_at=last))
    return 'created'


def _record(conn: Connection, user_id: str, agent_id: str, start: datetime, calls: int, result: str,
            verdict: Verdict | None) -> None:
    values = {'call_count': calls, 'result': result,
              'score': None if verdict is None else verdict.score,
              'threshold': None if verdict is None else verdict.threshold}
    stmt = pg_insert(WindowScore).values(score_id=uuid4(), user_id=user_id, agent_id=agent_id,
                                         window_start=start, **values)
    conn.execute(stmt.on_conflict_do_update(constraint='uq_score_window',
                                            set_={**values, 'updated_at': func.now()}))


def run_cycle(conn: Connection, cfg: DetectorSettings) -> CycleResult:
    """호출한 쪽이 트랜잭션을 관리한다. 실패하면 예외를 그대로 올려 롤백되게 한다."""
    if not conn.scalar(text('SELECT pg_try_advisory_xact_lock(:key)'), {'key': LOCK_KEY}):
        return CycleResult(skipped=True)
    result = CycleResult()
    histories: dict[tuple[str, str, date], History] = {}
    models: dict[tuple[str, str, date, bool], Trained | None] = {}
    pending = conn.execute(text(PENDING_SQL), {
        'tz': cfg.detect_timezone, 'lookback': timedelta(hours=cfg.detect_lookback_hours),
        'settle': SETTLE, 'limit': MAX_PER_CYCLE}).all()
    # 오래된 구간부터 잰다. 앞 날짜에 만든 알림(미판정)은 뒤 날짜의 학습 데이터에서 빠진다.
    for item in pending:
        start = item.window_start
        rows = conn.execute(text(EVENTS_SQL), {'user_id': item.user_id, 'agent_id': item.agent_id,
                                               'start': start, 'end': start + WINDOW}).all()
        day = item.local_start.date()
        key = (item.user_id, item.agent_id, day)
        if key not in histories:
            histories[key] = load_history(conn, *key, cfg)
        history = histories[key]
        current = window_features(rows, _hour(item.local_start), set(history.known))
        if (*key, current.detailed) not in models:
            models[(*key, current.detailed)] = train(history, current.detailed, cfg)
        trained = models[(*key, current.detailed)]

        if trained is None:
            outcome, verdict = 'no_model', None
            baseline = fixed_evidence(current.values, history, day, cfg)
        else:
            verdict = trained.model.judge(current.values)
            outcome = 'anomalous' if verdict.anomalous else 'normal'
            baseline = model_evidence(verdict, trained, day, cfg) if verdict.anomalous else None
        _record(conn, item.user_id, item.agent_id, start, len(rows), outcome, verdict)
        result.scored[outcome] = result.scored.get(outcome, 0) + 1
        made = save_alert(conn, item.user_id, item.agent_id, start, rows, baseline)
        if made == 'created':
            result.created += 1
        elif made == 'updated':
            result.updated += 1
    return result


def run_once(engine: Engine, cfg: DetectorSettings) -> CycleResult:
    with engine.begin() as conn:
        return run_cycle(conn, cfg)


def run_forever(engine: Engine, cfg: DetectorSettings, stop: threading.Event) -> None:
    logger.info('detector started: interval=%ss timezone=%s model=%s',
                cfg.detector_interval_seconds, cfg.detect_timezone, MODEL_NAME)
    while not stop.is_set():
        try:
            result = run_once(engine, cfg)
            if result.created or result.updated or result.skipped:
                logger.info('cycle: %s', result.describe())
        except SQLAlchemyError:
            # 이 주기는 롤백됐다. 다음 주기에 같은 구간을 다시 잰다.
            logger.exception('detection cycle failed; retrying next cycle')
        stop.wait(cfg.detector_interval_seconds)
    logger.info('detector stopped')
