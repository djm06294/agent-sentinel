"""학습 모델 탐지 주기 (docs/ANOMALY_DETECTION.md 12절).

끝난 10분 구간마다 주체의 직전 기준 기간(기본 14일) 구간들로 모델을 학습하고, 이번 구간의 벗어남 점수를 잰다.
점수가 알림 기준을 넘으면 BEHAVIOR_ANOMALY 알림을 만든다. 모델은 저장하지 않고 필요할 때 학습한다(주체·날짜별 캐시).
한 주기는 한 트랜잭션이다. 점수는 window_scores에 남겨 같은 구간을 다시 재지 않고, 늦게 온 로그로 호출 수가 바뀌면 다시 잰다.
"""
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import WindowScore
from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL, USUAL_LOGS_SQL, WINDOW, WINDOW_SQL
from app.detector.config import DetectorSettings
from app.detector.features import BASIC, FEATURES, Feature, Window, window_features
from app.detector.model import MODEL_NAME, BehaviorModel, Verdict
from app.detector.rules import BEHAVIOR_ANOMALY, Finding
from app.detector.runner import Item, save_alert

logger = logging.getLogger('sentinel.detector.model')

MODEL_LOCK_KEY = 5_270_163_002  # pg advisory lock: 같은 구간을 두 탐지기가 함께 재지 않게 한다
MAX_PER_CYCLE = 200              # 한 주기에 잴 구간 수. 처음 켤 때 밀린 구간은 여러 주기에 나눠 잰다
LOOKBACK = timedelta(hours=48)   # 이보다 오래된 구간은 재지 않는다
SETTLE = timedelta(seconds=60)   # 구간이 끝난 뒤 로그가 마저 도착할 시간
SQL_SHARE = 0.8  # 평소 구간 중 이만큼 이상에 SQL 분석이 있어야 SQL 특징으로 학습한다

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


@dataclass(frozen=True)
class Trained:
    model: BehaviorModel
    featureset: str  # 'sql' 또는 'basic'
    active_windows: int
    active_days: int


@dataclass
class ModelResult:
    skipped: bool = False
    scored: dict[str, int] = field(default_factory=dict)  # 결과별 구간 수
    created: int = 0
    updated: int = 0

    def describe(self) -> str:
        if self.skipped:
            return 'skipped: another detector holds the model lock'
        made = ', '.join(f'{name}={n}' for name, n in sorted(self.scored.items())) or 'none'
        return f'scored=[{made}] created={self.created} updated={self.updated}'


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
            model = BehaviorModel(features, [w.values for _, w in windows], neighbors=cfg.model_neighbors,
                                  quantile=cfg.model_quantile, min_score=cfg.model_min_score)
            return Trained(model, name, len(windows), len({day for day, _ in windows}))
    return None


def evidence(verdict: Verdict, trained: Trained, day: date, cfg: DetectorSettings) -> dict:
    """알림에 남길 판단 근거. 테이블 이름·SQL 원문은 넣지 않는다."""
    aspects = [d.aspect for d in verdict.differences]
    title = ('·'.join(aspects[:2]) + ' 평소와 다름') if aspects else '여러 값이 조금씩 평소와 다름'
    return {
        'type': 'model',
        'period_start': (day - timedelta(days=cfg.detect_baseline_days)).isoformat(),
        'period_end': (day - timedelta(days=1)).isoformat(),
        'active_windows': trained.active_windows, 'active_days': trained.active_days,
        'model': MODEL_NAME, 'features': trained.featureset,
        'score': round(verdict.score, 2), 'threshold': round(verdict.threshold, 2),
        'severity': verdict.severity, 'title': title,
        'reason': (f'평소 {trained.active_windows}개 구간으로 학습한 모델과 비교한 벗어남 점수 '
                   f'{verdict.score:.1f}, 알림 기준 {verdict.threshold:.1f}.'),
        'differences': [d.as_dict() for d in verdict.differences],
    }


def _record(conn: Connection, user_id: str, agent_id: str, start: datetime, calls: int, result: str,
            verdict: Verdict | None) -> None:
    values = {'call_count': calls, 'result': result,
              'score': None if verdict is None else verdict.score,
              'threshold': None if verdict is None else verdict.threshold}
    stmt = pg_insert(WindowScore).values(score_id=uuid4(), user_id=user_id, agent_id=agent_id,
                                         window_start=start, **values)
    conn.execute(stmt.on_conflict_do_update(constraint='uq_score_window',
                                            set_={**values, 'updated_at': func.now()}))


def run_model_cycle(conn: Connection, cfg: DetectorSettings) -> ModelResult:
    """호출한 쪽이 트랜잭션을 관리한다. 실패하면 예외를 그대로 올려 롤백되게 한다."""
    if not conn.scalar(text('SELECT pg_try_advisory_xact_lock(:key)'), {'key': MODEL_LOCK_KEY}):
        return ModelResult(skipped=True)
    result = ModelResult()
    histories: dict[tuple[str, str, date], History] = {}
    models: dict[tuple[str, str, date, bool], Trained | None] = {}
    pending = conn.execute(text(PENDING_SQL), {'tz': cfg.detect_timezone, 'lookback': LOOKBACK,
                                               'settle': SETTLE, 'limit': MAX_PER_CYCLE}).all()
    for item in pending:
        start, end = item.window_start, item.window_start + WINDOW
        rows = conn.execute(text(EVENTS_SQL), {'user_id': item.user_id, 'agent_id': item.agent_id,
                                               'start': start, 'end': end}).all()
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
            _record(conn, item.user_id, item.agent_id, start, len(rows), 'no_model', None)
            result.scored['no_model'] = result.scored.get('no_model', 0) + 1
            continue
        verdict = trained.model.judge(current.values)
        outcome = 'anomalous' if verdict.anomalous else 'normal'
        _record(conn, item.user_id, item.agent_id, start, len(rows), outcome, verdict)
        result.scored[outcome] = result.scored.get(outcome, 0) + 1
        made = save_alert(
            conn, BEHAVIOR_ANOMALY, Item(start, 'window', item.user_id, item.agent_id, day), end, len(rows),
            rows[0].timestamp, rows[-1].timestamp,
            lambda: Finding(BEHAVIOR_ANOMALY, 1, evidence(verdict, trained, day, cfg)) if verdict.anomalous else None)
        if made == 'created':
            result.created += 1
        elif made == 'updated':
            result.updated += 1
    return result


def run_model_once(engine: Engine, cfg: DetectorSettings) -> ModelResult:
    with engine.begin() as conn:
        return run_model_cycle(conn, cfg)


def run_model_forever(engine: Engine, cfg: DetectorSettings, stop: threading.Event) -> None:
    logger.info('model detector started: interval=%ss timezone=%s model=%s',
                cfg.detector_interval_seconds, cfg.detect_timezone, MODEL_NAME)
    while not stop.is_set():
        try:
            result = run_model_once(engine, cfg)
            if result.created or result.updated or result.skipped:
                logger.info('model cycle: %s', result.describe())
        except SQLAlchemyError:
            # 이 주기는 롤백됐다. 다음 주기에 같은 구간을 다시 잰다.
            logger.exception('model cycle failed; retrying next cycle')
        stop.wait(cfg.detector_interval_seconds)
    logger.info('model detector stopped')
