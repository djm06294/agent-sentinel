"""평소 행동 학습 모델 (docs/ANOMALY_DETECTION.md 4절).

주체(사용자·에이전트)마다 평소 10분 구간들의 특징을 학습하고, 새 구간이 평소와 얼마나 다른지 잰다.
정상 기록만으로 학습하는 비지도 이상탐지이며 정답 표시가 필요 없다. 두 점수를 함께 본다.

- 고립 점수 (Isolation Forest, scikit-learn): 평소 값들 사이에서 드문 조합일수록 높다(0~1).
  알림 기준 = max(0.5, 평소 구간 고립 점수의 상위 분위수).
- 범위 밖 점수: 특징마다 평소 최솟값~최댓값을 벗어난 만큼을 평소 표준편차(평소 늘 같던 값은 최소 단위)로 나눠 합친 길이.
  Isolation Forest는 평소 범위 안에서만 나누므로, 평소보다 훨씬 큰 값이나 처음 보는 값(첫 DELETE 등)은
  고립 점수가 높아지지 않는다. 이 점수가 그 경우를 잡는다.
- 벗어남 점수 = max(고립 점수 ÷ 고립 기준, 범위 밖 점수 ÷ 범위 밖 기준). 1을 넘으면 알림.
"""
import math
import statistics
from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import IsolationForest

from app.detector.features import Feature

MODEL_NAME = 'iforest-v1'
ISOLATION_FLOOR = 0.5  # 고립 점수 0.5 이하는 뚜렷한 이상이 아니다 (Isolation Forest 원 논문 기준)
EXPLAIN_MIN = 1.0  # 이 이상 다른 특징만 "다른 점"으로 보여 준다 (최소 단위 기준)
MAX_DIFFERENCES = 3


@dataclass(frozen=True)
class Difference:
    aspect: str
    usual: str
    current: str

    def as_dict(self) -> dict:
        return {'aspect': self.aspect, 'usual': self.usual, 'current': self.current}


def severity(ratio: float) -> str:
    """확인 우선순위. ratio는 이번 값 ÷ 알림 기준."""
    return 'high' if ratio >= 2 else 'medium' if ratio >= 1.5 else 'low'


@dataclass(frozen=True)
class Verdict:
    isolation: float          # 고립 점수 (0~1)
    isolation_limit: float    # 고립 기준
    outside: float            # 범위 밖 점수
    outside_limit: float      # 범위 밖 기준
    differences: list[Difference]

    @property
    def score(self) -> float:
        """벗어남 점수: 두 점수를 각 기준으로 나눈 값 중 큰 것. 1을 넘으면 알림."""
        return max(self.isolation / self.isolation_limit, self.outside / self.outside_limit)

    @property
    def threshold(self) -> float:
        return 1.0

    @property
    def anomalous(self) -> bool:
        return self.score > self.threshold

    @property
    def severity(self) -> str:
        return severity(self.score / self.threshold)


def _columns(feature: Feature, value: float) -> list[float]:
    if feature.kind == 'hour':
        angle = 2 * math.pi * value / 24
        return [math.sin(angle), math.cos(angle)]
    return [math.log1p(max(value, 0.0))]


def _number(value: float, unit: str) -> str:
    return f'{round(value):,}{unit}'


class BehaviorModel:
    def __init__(self, features: tuple[Feature, ...], windows: list[dict[str, float]], *,
                 trees: int, samples: int, quantile: float, outside_limit: float):
        if len(windows) < 2:
            raise ValueError('at least two windows are required')
        self.features = features
        self.windows = windows
        self.outside_limit = outside_limit
        # 특징 하나가 열 1개(개수) 또는 2개(시각)로 바뀐다
        self.spans: list[slice] = []
        floors: list[float] = []
        for feature in features:
            width = len(_columns(feature, 0))
            self.spans.append(slice(len(floors), len(floors) + width))
            floors += [feature.floor] * width
        raw = np.array([self._row(w) for w in windows])
        self.scale = np.maximum(raw.std(axis=0), np.array(floors))
        self.points = raw / self.scale
        self.low, self.high = self.points.min(axis=0), self.points.max(axis=0)
        # 같은 입력이면 같은 결과가 나오도록 난수를 고정한다
        self.forest = IsolationForest(n_estimators=trees, max_samples=min(samples, len(windows)),
                                      random_state=0).fit(self.points)
        usual = -self.forest.score_samples(self.points)
        self.isolation_limit = max(ISOLATION_FLOOR, float(np.quantile(usual, quantile)))

    def _row(self, values: dict[str, float]) -> list[float]:
        return [c for f in self.features for c in _columns(f, values[f.name])]

    def judge(self, values: dict[str, float]) -> Verdict:
        point = np.array(self._row(values)) / self.scale
        isolation = float(-self.forest.score_samples(point[None, :])[0])
        beyond = np.maximum(0.0, np.maximum(point - self.high, self.low - point))
        outside = float(np.linalg.norm(beyond))
        nearest = self.points[int(np.argmin(((self.points - point) ** 2).sum(axis=1)))]
        return Verdict(isolation, self.isolation_limit, outside, self.outside_limit,
                       self._explain(values, point - nearest))

    def _explain(self, values: dict[str, float], gap: np.ndarray) -> list[Difference]:
        """가장 비슷한 평소 구간과 가장 크게 다른 특징. 표시 값은 평소 구간 전체의 분포로 쓴다."""
        ranked = sorted(((float(np.linalg.norm(gap[span])), feature)
                         for feature, span in zip(self.features, self.spans)), key=lambda x: -x[0])
        return [self._describe(feature, values[feature.name]) for size, feature in ranked[:MAX_DIFFERENCES]
                if size >= EXPLAIN_MIN]

    def _describe(self, feature: Feature, current: float) -> Difference:
        usual = [w[feature.name] for w in self.windows]
        if feature.kind == 'hour':
            hours = sorted({int(h) for h in usual})
            shown = '·'.join(f'{h:02d}' for h in hours[:8]) + ('…' if len(hours) > 8 else '')
            return Difference(feature.label, f'주로 {shown}시', f'{int(current):02d}시')
        middle, top = statistics.median(usual), max(usual)
        text = (_number(top, feature.unit) if middle == top
                else f'보통 {_number(middle, feature.unit)}, 최대 {_number(top, feature.unit)}')
        return Difference(feature.label, text, _number(current, feature.unit))
