"""이상탐지 시연용 합성 로그 (docs/ANOMALY_DETECTION.md 11절 15).

Log API로 시연 주체의 평소 기록(지정한 날 직전 7일)과 그날의 이상 행동 3가지를 보낸다.
탐지기(log-detector)가 돌고 있으면 한 주기 안에 항목별 알림이 1건씩 생긴다.

    python tools/simulate_anomalies.py [--base-url URL] [--day YYYY-MM-DD] [--user ID] [--agent ID] [--no-wait]

- 실사용 로그와 섞이지 않게 별도 ID(기본 demo-user / demo-agent)만 쓴다.
- 시각은 한국 시각(+09:00)이다. 탐지기의 DETECT_TIMEZONE이 Asia/Seoul일 때 의도한 시간대에 들어간다.
- 기본 날짜는 어제라 모든 로그가 과거 시각이다. 다시 실행하면 같은 구간에 로그가 더해져 알림 건수만 늘어난다.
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
EXPECTED = {'CALL_SPIKE', 'FAILURE_SPIKE', 'UNUSUAL_HOUR'}


class Sender:
    def __init__(self, client: httpx.Client, user: str, agent: str):
        self.client, self.user, self.agent = client, user, agent
        self.session = 'demo-' + uuid4().hex
        self.sequence = 0

    def send(self, start: datetime, n: int, step: timedelta, failures: int = 0) -> None:
        """start부터 step 간격으로 n건. 앞의 failures건은 실패로 보낸다."""
        for i in range(n):
            failed = i < failures
            payload = {
                'timestamp': (start + i * step).isoformat(), 'user_id': self.user, 'agent_id': self.agent,
                'session_id': self.session, 'request_id': str(uuid4()), 'sequence_no': self.sequence,
                'tool_name': 'execute_sql', 'action': 'tool_call', 'resource': 'mcp:dbhub',
                'status': 'failure' if failed else 'success', 'duration_ms': 40,
                'error_code': 'TOOL_EXECUTION_FAILED' if failed else None,
                'metadata': {'transport': 'stdio', 'resource_type': 'service'},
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

        # 평소: 직전 7일, 매일 10시·14시에 10분마다 5–9건. 두 번째 구간에는 실패 1건.
        for back in range(HISTORY_DAYS, 0, -1):
            for hour in USUAL_HOURS:
                for i, n in enumerate(USUAL_CALLS):
                    sender.send(at(args.day - timedelta(days=back), hour, i * 10), n, timedelta(seconds=20),
                                failures=1 if i == 1 else 0)
        history = sender.sequence
        # 그날의 이상 행동
        sender.send(at(args.day, 10, 20), 45, timedelta(seconds=5))               # 호출 급증 (기준 20건)
        sender.send(at(args.day, 14, 20), 15, timedelta(seconds=10), failures=12)  # 실패 급증 (기준 5건)
        sender.send(at(args.day, 3, 0), 5, timedelta(minutes=1))                  # 평소와 다른 시간대 (03시)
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
            if EXPECTED <= {a['rule_id'] for a in todays}:
                for a in sorted(todays, key=lambda a: a['window_start']):
                    start = datetime.fromisoformat(a['window_start']).astimezone(KST)
                    print(f"  {a['rule_id']:<14} {start:%m-%d %H:%M} 건수 {a['event_count']} / 기준 {a['threshold']}"
                          f"  ({a['baseline'].get('type')})")
                return 0
            if time.monotonic() > deadline:
                print('알림이 아직 없습니다. log-detector가 실행 중인지 확인하세요: docker compose ps log-detector',
                      file=sys.stderr)
                return 1
            time.sleep(3)


if __name__ == '__main__':
    sys.exit(main())
