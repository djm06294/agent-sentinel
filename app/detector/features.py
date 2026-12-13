"""10분 구간의 행동 특징 (docs/ANOMALY_DETECTION.md 4절).

학습 모델이 평소 행동을 배우고 이번 행동과 비교하는 숫자다. SQL 원문·테이블 이름은 특징 밖으로 내보내지 않는다.
"""
import statistics
from dataclasses import dataclass

# Gateway가 SQL을 분석해 action에 남기는 종류 (docs/GATEWAY_LOG_SPEC.md 2절)
SQL_KINDS = ('read', 'insert', 'update', 'delete', 'ddl', 'privilege', 'other', 'unknown')
OTHER_TABLE = 'other'  # Gateway가 규칙 밖 테이블 이름 대신 쓰는 값. 어떤 테이블인지 모르므로 새 테이블로 세지 않는다.


@dataclass(frozen=True)
class Feature:
    name: str
    label: str      # 관리자에게 보여 줄 이름. 바꾸면 콘솔의 항목 분류(admin-frontend/src/lib/alerts.ts)도 고친다.
    kind: str       # count: 개수(로그 눈금), hour: 시각(원형)
    floor: float    # 거리를 잴 때의 최소 단위. 평소 늘 같던 값이 조금 달라졌을 때 과하게 보이지 않게 한다.
    unit: str = ''
    sql: bool = False  # Gateway SQL 분석이 있어야 계산되는 값


_SQL_KIND_LABELS = {
    'read': '조회 SQL', 'insert': '추가(INSERT)', 'update': '수정(UPDATE)', 'delete': '삭제(DELETE)',
    'ddl': '구조 변경(DDL)', 'privilege': '권한 변경', 'other': '기타 SQL', 'unknown': '분석 못 한 SQL',
}

# 최소 단위가 작을수록 그 값의 변화에 민감하다. 평소 한 번도 하지 않던 종류의 SQL은 한 번만 해도
# 알림 기준(기본 3)을 넘도록 0.15로 둔다: log(1+1) / 0.15 ≈ 4.6. 조회와 분석 실패는 흔하므로 덜 민감하게 둔다.
FEATURES: tuple[Feature, ...] = (
    Feature('calls', '호출 수', 'count', 0.5, '건'),
    Feature('failures', '실패 수', 'count', 0.5, '건'),
    Feature('searches', '구조 검색 수', 'count', 0.5, '건'),
    Feature('duration_ms', '응답 시간(중앙값)', 'count', 0.5, 'ms'),
    Feature('hour', '시간대', 'hour', 0.25),
    *(Feature(f'sql_{kind}', label, 'count', 0.5 if kind in ('read', 'unknown') else 0.15, '건', sql=True)
      for kind, label in _SQL_KIND_LABELS.items()),
    Feature('rows_returned', '받은 행(합계)', 'count', 0.5, '행', sql=True),
    Feature('rows_returned_max', '받은 행(한 번 최대)', 'count', 0.5, '행', sql=True),
    Feature('rows_changed', '바뀐 행(합계)', 'count', 0.5, '행', sql=True),
    Feature('rows_changed_max', '바뀐 행(한 번 최대)', 'count', 0.5, '행', sql=True),
    Feature('tables_used', '쓴 테이블 수', 'count', 0.5, '개', sql=True),
    Feature('new_tables', '처음 쓴 테이블 수', 'count', 0.3, '개', sql=True),
    Feature('request_bytes_max', '요청 크기(최대)', 'count', 0.5, '바이트', sql=True),
)
BASIC = tuple(f for f in FEATURES if not f.sql)


@dataclass(frozen=True)
class Window:
    """한 구간의 특징. values는 FEATURES 이름 → 원래 값(개수, 시각)."""
    values: dict[str, float]
    tables: frozenset[str]  # 새 테이블을 세는 데만 쓴다. 모델·알림에는 들어가지 않는다.
    detailed: bool          # 모든 호출에 Gateway SQL 분석이 있는지


def _count(meta, key: str) -> int | None:
    """metadata의 0 이상 정수. 없거나 모양이 다르면 None."""
    value = meta.get(key) if isinstance(meta, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _tables(meta) -> set[str]:
    names = meta.get('tables') if isinstance(meta, dict) else None
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def window_features(rows, hour: float, known: set[str]) -> Window:
    """rows: 구간의 허용된 호출 (tool_name, failed, duration_ms, action, meta). hour: 구간 시작의 현지 시각(시 단위).
    known: 이미 쓴 적 있는 테이블. 여기에 없는 이름의 수가 new_tables다."""
    detailed = bool(rows) and all(_count(row.meta, 'request_bytes') is not None for row in rows)
    values = {
        'calls': len(rows),
        'failures': sum(bool(row.failed) for row in rows),
        'searches': sum(row.tool_name == 'search_objects' for row in rows),
        'duration_ms': statistics.median(row.duration_ms for row in rows) if rows else 0,
        'hour': hour,
    }
    tables: set[str] = set()
    if detailed:
        for kind in SQL_KINDS:
            values[f'sql_{kind}'] = sum(row.action == kind for row in rows)
        returned = [_count(row.meta, 'result_count') or 0 for row in rows]
        changed = [_count(row.meta, 'rows_affected') or 0 for row in rows]
        tables = set().union(*(_tables(row.meta) for row in rows))
        values.update(
            rows_returned=sum(returned), rows_returned_max=max(returned),
            rows_changed=sum(changed), rows_changed_max=max(changed),
            tables_used=len(tables),
            new_tables=sum(name != OTHER_TABLE and name not in known for name in tables),
            request_bytes_max=max(_count(row.meta, 'request_bytes') for row in rows),
        )
    return Window(values, frozenset(tables), detailed)
