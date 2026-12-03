"""AI 판단: 한 구간의 행동이 그 주체의 평소 행동과 다른지 Claude에게 묻는다 (docs/ANOMALY_DETECTION.md 12절).

AI에 보내는 것은 ai_cycle.py가 만든 요약과 호출 기록뿐이다.
사용자·에이전트·세션 ID, SQL, 테이블 이름, 조회 결과는 들어가지 않는다. SQL은 종류와 행·테이블 수로만 들어간다.
"""
import json
import logging
from dataclasses import dataclass
from typing import Literal, Protocol

import anthropic
from pydantic import BaseModel, ConfigDict, ValidationError

logger = logging.getLogger('sentinel.detector.ai')

MAX_TOKENS = 8000
FALLBACK_BETA = 'server-side-fallback-2026-07-01'

SYSTEM_PROMPT = """\
당신은 AI 에이전트의 데이터베이스 접근을 감시하는 분석가다.
한 주체(사용자와 에이전트 쌍)의 10분 동안의 호출이 그 주체의 평소 행동과 다른지 판단한다.

입력은 JSON이다.
- usual: 직전 기준 기간의 평소 행동 요약
- recent: 바로 앞 1시간의 10분 구간들
- current: 판단할 10분 구간의 요약
- events: 판단할 구간의 호출 기록. at은 구간 시작부터 지난 초, session은 구간 안의 연결 번호

SQL 분석 항목 (Gateway가 SQL을 분석해 남긴 값. 예전 기록에는 없다)
- kind: SQL 종류. read 조회, insert·update·delete 쓰기, ddl 구조 변경, privilege 권한·역할 변경, other 그 밖의 명령, unknown 분석하지 못함
- rows: 에이전트가 받은 행 수. changed: 쓰기로 바뀐 행 수. tables: 쓴 테이블 수. bytes: 요청 크기
- new_tables: usual 기간에 한 번도 쓰지 않은 테이블 수
- usual의 sql_kinds는 종류별 호출 수와 그 종류를 쓴 날 수, rows_changed_per_write는 바뀐 행이 있는 호출 기준이다
- usual.detail_ratio는 평소 기록 중 SQL 분석이 있는 비율이다. 낮으면 SQL 분석 항목의 평소 값은 일부 기록만으로 계산한 것이다
- usual에 SQL 분석 항목이 없으면 평소 기록에 분석이 없다는 뜻이다. 이때 new_tables는 계산하지 않는다

판단 방법
- 고정된 기준값이 아니라 usual과 recent에 비추어 판단한다. 호출량, 실패, 도구 비율, 응답 시간, 호출 간격과 순서, 시간대, SQL 종류, 행 수, 테이블을 함께 본다.
- 평소에 하지 않던 종류의 SQL, 평소보다 훨씬 많이 가져가거나 바꾼 행, 평소 쓰지 않던 테이블은 평소와 다른 행동의 단서다. 평소에도 하던 일이면 평소 행동이다.
- 평소의 변동 폭 안에 있는 차이, 업무 중 흔한 몇 번의 실패는 평소 행동이다.
- 관리자가 알림을 하나씩 확인한다. 평소와 다르다고 설명할 수 있을 때만 unusual을 true로 한다.
- SQL 원문, 테이블 이름, 조회 결과는 볼 수 없다. 입력에 없는 사실을 추측하지 않는다.

출력
- title: 무엇이 다른지 짧은 구절
- reason: 관리자가 읽을 한국어 한두 문장. 평소 값과 이번 값을 숫자로 비교한다
- differences: 가장 크게 다른 점 최대 3개. 평소와 같으면 빈 배열
- severity: 확인이 급한 정도. 평소와 같으면 low
"""

_TEXT = {'type': 'string'}
OUTPUT_SCHEMA = {
    'type': 'object',
    'properties': {
        'unusual': {'type': 'boolean'},
        'severity': {'type': 'string', 'enum': ['low', 'medium', 'high']},
        'title': _TEXT,
        'reason': _TEXT,
        'differences': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {'aspect': _TEXT, 'usual': _TEXT, 'current': _TEXT},
            'required': ['aspect', 'usual', 'current'], 'additionalProperties': False}},
    },
    'required': ['unusual', 'severity', 'title', 'reason', 'differences'],
    'additionalProperties': False,
}


class Difference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    aspect: str
    usual: str
    current: str


class Verdict(BaseModel):
    model_config = ConfigDict(extra='forbid')
    unusual: bool
    severity: Literal['low', 'medium', 'high']
    title: str
    reason: str
    differences: list[Difference]

    def clipped(self) -> dict:
        """저장·표시용. 길이 제한은 JSON 스키마로 강제할 수 없어 여기서 자른다."""
        return {
            'unusual': self.unusual, 'severity': self.severity,
            'title': self.title.strip()[:80], 'reason': self.reason.strip()[:600],
            'differences': [{'aspect': d.aspect[:60], 'usual': d.usual[:120], 'current': d.current[:120]}
                            for d in self.differences[:3]],
        }


@dataclass(frozen=True)
class Outcome:
    result: Literal['usual', 'unusual', 'declined', 'invalid']
    model: str
    verdict: dict | None
    input_tokens: int
    output_tokens: int


class JudgeUnavailable(Exception):
    """일시적인 오류. 이 구간은 다음 주기에 다시 판단한다."""


class JudgeMisconfigured(Exception):
    """키·모델·결제 등 설정 문제. 고치기 전에는 다시 물어도 실패한다."""


class Judge(Protocol):
    def judge(self, payload: dict) -> Outcome: ...


class ClaudeJudge:
    def __init__(self, model: str, client: anthropic.Anthropic | None = None):
        self.model = model
        try:
            # 키는 SDK가 ANTHROPIC_API_KEY 등 환경에서 읽는다. 코드나 로그에 남기지 않는다.
            self.client = client or anthropic.Anthropic(timeout=60.0, max_retries=1)
        except anthropic.AnthropicError as error:
            raise JudgeMisconfigured(type(error).__name__) from None

    def judge(self, payload: dict) -> Outcome:
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                messages=[{'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': OUTPUT_SCHEMA}},
                betas=[FALLBACK_BETA],
                fallbacks='default',
            )
        except (anthropic.RateLimitError, anthropic.APIConnectionError) as error:
            raise JudgeUnavailable(type(error).__name__) from None
        except anthropic.APIStatusError as error:
            detail = f'{type(error).__name__} status={error.status_code} request_id={error.request_id}'
            if error.status_code >= 500 or error.status_code in (408, 409):
                raise JudgeUnavailable(detail) from None
            raise JudgeMisconfigured(detail) from None
        except (anthropic.AnthropicError, TypeError) as error:
            # 자격 증명이 전혀 없으면 SDK가 요청 전에 이 오류들을 낸다.
            raise JudgeMisconfigured(type(error).__name__) from None

        usage = (response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == 'refusal':
            return Outcome('declined', response.model, None, *usage)
        text = next((block.text for block in response.content if block.type == 'text'), '')
        try:
            verdict = Verdict.model_validate_json(text)
        except ValidationError:
            logger.warning('unreadable verdict: stop_reason=%s request_id=%s', response.stop_reason, response._request_id)
            return Outcome('invalid', response.model, None, *usage)
        return Outcome('unusual' if verdict.unusual else 'usual', response.model, verdict.clipped(), *usage)
