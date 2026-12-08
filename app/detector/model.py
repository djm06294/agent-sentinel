"""평소 행동 학습 모델 (docs/ANOMALY_DETECTION.md 4절).

주체(사용자·에이전트)마다 평소 10분 구간들의 특징을 학습하고, 새 구간이 그중 가장 비슷한 구간들과 얼마나
다른지(벗어남 점수)를 잰다. k-최근접 이웃 거리 기반의 비지도 이상탐지다. 정상 기록만으로 학습하며 정답 표시가 필요 없다.

- 각 특징은 평소 값의 표준편차로 나눠 같은 눈금으로 맞춘다. 평소 늘 같던 값은 최소 단위(Feature.floor)로 나눈다.
- 벗어남 점수 = 가장 가까운 평소 구간 k개까지의 평균 거리.
- 알림 기준 = max(최소 점수, 평소 구간 각각을 나머지로 잰 점수의 상위 분위수). 평소 변동이 큰 주체는 기준도 높다.
"""
import math
import statistics
from dataclasses import dataclass

import numpy as np

from app.detector.features import Feature

MODEL_NAME = 'knn-v1'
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
    score: float
    threshold: float
    anomalous: bool
    differences: list[Difference]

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
                 neighbors: int, quantile: float, min_score: float):
        if len(windows) < 2:
            raise ValueError('at least two windows are required')
        self.features = features
        self.windows = windows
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
        self.k = max(1, min(neighbors, len(windows) - 1))
        self.threshold = max(min_score, float(np.quantile(self._training_scores(), quantile)))

    def _row(self, values: dict[str, float]) -> list[float]:
        return [c for f in self.features for c in _columns(f, values[f.name])]

    def _training_scores(self) -> np.ndarray:
        """평소 구간 각각을 나머지 구간으로 잰 벗어남 점수 (자기 자신 제외)."""
        squared = (self.points ** 2).sum(axis=1)
        distances = np.sqrt(np.clip(squared[:, None] + squared[None, :] - 2 * self.points @ self.points.T, 0, None))
        np.fill_diagonal(distances, np.inf)
        return np.sort(distances, axis=1)[:, :self.k].mean(axis=1)

    def judge(self, values: dict[str, float]) -> Verdict:
        point = np.array(self._row(values)) / self.scale
        distances = np.sqrt(((self.points - point) ** 2).sum(axis=1))
        score = float(np.sort(distances)[:self.k].mean())
        nearest = self.points[int(np.argmin(distances))]
        return Verdict(score, self.threshold, score > self.threshold, self._explain(values, point - nearest))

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
