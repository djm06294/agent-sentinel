"""알림 항목(rule_id)과 항목마다 근거로 보여 줄 로그 (docs/ANOMALY_DETECTION.md 6·7절).

탐지기는 BEHAVIOR_ANOMALY(평소와 다른 행동)만 만든다. 나머지 셋은 탐지를 학습 모델로 합치기 전의
기준값 탐지가 만든 알림이다. 이미 쌓인 알림을 계속 조회·판정할 수 있게 남겨 둔다.
"""
from app.detector.baseline import ALLOWED_SQL, FAILURE_SQL

BEHAVIOR_ANOMALY = 'BEHAVIOR_ANOMALY'

# 항목마다 세는 로그 (behavior_logs 별칭 l). 알림 상세의 근거 로그도 이 조건으로 다시 조회한다.
COUNTED_SQL = {
    BEHAVIOR_ANOMALY: ALLOWED_SQL,
    'CALL_SPIKE': ALLOWED_SQL,
    'FAILURE_SPIKE': f'{ALLOWED_SQL} AND {FAILURE_SQL}',
    'UNUSUAL_HOUR': ALLOWED_SQL,
}
