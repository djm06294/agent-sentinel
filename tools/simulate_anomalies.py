"""이상탐지 시연용 합성 로그 (docs/ANOMALY_DETECTION.md 4·12절).

Log API로 시연 주체의 평소 기록(지정한 날 직전 7일)과 그날의 이상 행동 3가지를 보낸다.
로그에는 Gateway가 남기는 SQL 분석 값(종류, 테이블, 행 수, 요청 크기)을 넣는다.
탐지기(log-detector)가 돌고 있으면 한 주기 안에 알림이 생긴다.
학습 모델(DETECT_METHOD=model, 기본)이면 이상 행동 구간마다 BEHAVIOR_ANOMALY 1건씩 3건,
기준값(rules)이면 CALL_SPIKE·FAILURE_SPIKE·UNUSUAL_HOUR가 1건씩 생긴다.

    python tools/simulate_anomalies.py [--base-url URL] [--day YYYY-MM-DD] [--user ID] [--agent ID] [--no-wait]

- 실사용 로그와 섞이지 않게 별도 ID(기본 demo-user / demo-agent)만 쓴다.
- 시각은 한국 시각(+09:00)이다. 탐지기의 DETECT_TIMEZONE이 Asia/Seoul일 때 의도한 시간대에 들어간다.
- 기본 날짜는 어제라 모든 로그가 과거 시각이다. 다시 실행하면 같은 구간에 로그가 더해져 알림 건수만 늘어난다.
- 학습 모델은 최근 48시간 안의 구간만 잰다. --day를 그보다 이전으로 주면 학습 모델 알림이 생기지 않는다.
- 개발 로그 DB에 합성 로그를 남기며 지우지 않는다.
"""
import argparse
import sys
import time
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import httpx

KST = timezone(timedelta(hours=9))
HISTORY_DAYS = 7
USUAL_HOURS = (10, 14)
USUAL_CALLS = (6, 8, 7, 5, 9, 7)  # 한 시간의 10분 구간별 호출 수. 평균 7건
EXPECTED = {'CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR'}  # 기준값 탐지
MODEL_RULE, MODEL_EXPECTED = 'BEHAVIOR_ANOMALY', 3              # 학습 모델: 이상 행동 구간 3개
USUAL_TABLES = ('orders', 'customers', 'products')


def read(i: int) -> tuple[str, dict]:
    """평소의 조회: 세 테이블을 돌아가며 5–34행을 받는다."""
    table = USUAL_TABLES[i % len(USUAL_TABLES)]
    return 'read', {'tables': [table], 'table_count': 1, 'result_count': 5 + (i * 7) % 30,
                    'request_bytes': 80 + (i * 13) % 60}


class Sender:
    def __init__(self, client: httpx.Client, user: str, agent: str):
        self.client, self.user, self.agent = client, user, agent
        self.session = 'demo-' + uuid4().hex
        self.sequence = 0

    def send(self, start: datetime, n: int, step: timedelta, failures: int = 0, sql=read) -> None:
        """start부터 step 간격으로 n건. 앞의 failures건은 실패로 보낸다. sql(i)는 SQL 종류와 분석 값."""
        for i in range(n):
            failed = i < failures
            action, meta = sql(i)
            if failed:  # 실패한 호출은 결과 행 수가 없다
                meta = {k: v for k, v in meta.items() if k not in ('result_count', 'rows_affected')}
            payload = {
                'timestamp': (start + i * step).isoformat(), 'user_id': self.user, 'agent_id': self.agent,
                'session_id': self.session, 'request_id': str(uuid4()), 'sequence_no': self.sequence,
                'tool_name': 'execute_sql', 'action': action, 'resource': 'mcp:dbhub',
                'status': 'failure' if failed else 'success', 'duration_ms': 40,
                'error_code': 'TOOL_EXECUTION_FAILED' if failed else None,
                'metadata': {'transport': 'stdio', 'resource_type': 'table', **meta},
            }
            response = self.client.post('/api/v1/logs', json=payload)
            if response.status_code != 201:
                raise SystemExit(f'로그 저장 실패 {response.status_code}: {response.text}')
            self.sequence += 1


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def main() -> int:
    yesterday = (datetime.now(KST) - timedelta(days=1)).date()
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--day', type=date.fromisoformat, default=yesterday, help='이상 행동을 넣을 날 (기본 어제)')
    parser.add_argument('--user', default='demo-user')
    parser.add_argument('--agent', default='demo-agent')
    parser.add_argument('--no-wait', action='store_true', help='알림 생성을 기다리지 않는다')
    parser.add_argument('--timeout', type=int, default=90, help='알림을 기다릴 최대 초')
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url, timeout=10) as client:
        client.get('/ready').raise_for_status()
        sender = Sender(client, args.user, args.agent)

        # 평소: 직전 7일, 매일 10시·14시에 10분마다 5–9건 조회. 두 번째 구간에는 실패 1건.
        for back in range(HISTORY_DAYS, 0, -1):
            for hour in USUAL_HOURS:
                for i, n in enumerate(USUAL_CALLS):
                    sender.send(at(args.day - timedelta(days=back), hour, i * 10), n, timedelta(seconds=20),
                                failures=1 if i == 1 else 0)
        history = sender.sequence
        # 그날의 이상 행동
        def mass_delete(i: int) -> tuple[str, dict]:  # 마지막 5건은 한 번에 800행씩 지우는 DELETE
            if i < 40:
                return read(i)
            return 'delete', {'tables': ['orders'], 'table_count': 1, 'rows_affected': 800, 'request_bytes': 70}

        def new_table_dump(i: int) -> tuple[str, dict]:  # 마지막 1건은 평소 안 쓰던 테이블에서 5만 행 조회
            if i < 14:
                return read(i)
            return 'read', {'tables': ['payroll'], 'table_count': 1, 'result_count': 50_000, 'request_bytes': 60}

        sender.send(at(args.day, 10, 20), 45, timedelta(seconds=5), sql=mass_delete)  # 호출 급증 + 대량 삭제
        sender.send(at(args.day, 14, 20), 15, timedelta(seconds=10), failures=12,       # 실패 급증 + 새 테이블 대량 조회
                    sql=new_table_dump)
        sender.send(at(args.day, 3, 0), 5, timedelta(minutes=1))                      # 평소와 다른 시간대 (03시)
        print(f'저장 완료: 평소 기록 {history}건 + 이상 행동 {sender.sequence - history}건 '
              f'(user_id={args.user}, agent_id={args.agent}, session_id={sender.session}, 날짜 {args.day})')

        if args.no_wait:
            return 0
        deadline = time.monotonic() + args.timeout
        while True:
            alerts = client.get('/api/v1/alerts', params={'user_id': args.user, 'agent_id': args.agent,
                                                           'limit': 200}).json()['data']
            todays = [a for a in alerts if datetime.fromisoformat(a['window_start']).astimezone(KST).date()
                      == args.day]
            model = [a for a in todays if a['rule_id'] == MODEL_RULE]
            if EXPECTED <= {a['rule_id'] for a in todays} or len(model) >= MODEL_EXPECTED:
                for a in sorted(todays, key=lambda a: a['window_start']):
                    start = datetime.fromisoformat(a['window_start']).astimezone(KST)
                    base = a['baseline']
                    if a['rule_id'] == MODEL_RULE:
                        detail = f"점수 {base['score']} / 기준 {base['threshold']}  {base['title']}"
                    else:
                        detail = f"건수 {a['event_count']} / 기준 {a['threshold']}  ({base.get('type')})"
                    print(f"  {a['rule_id']:<16} {start:%m-%d %H:%M} {detail}")
                return 0
            if time.monotonic() > deadline:
                print('알림이 아직 없습니다. log-detector가 실행 중인지 확인하세요: docker compose ps log-detector',
                      file=sys.stderr)
                return 1
            time.sleep(3)


if __name__ == '__main__':
    sys.exit(main())
