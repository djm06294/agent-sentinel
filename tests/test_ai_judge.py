"""AI 판단 요청·응답 처리 (DB 불필요). 실제 Anthropic SDK에 가짜 HTTP 응답을 물려 요청 형식까지 확인한다."""
import json

import anthropic
import httpx2
import pytest

from app.detector.ai_judge import ClaudeJudge, JudgeMisconfigured, JudgeUnavailable

VERDICT = {'unusual': True, 'severity': 'high', 'title': '도구 검색만 반복',
           'reason': '평소 검색 비율은 0.1인데 이번에는 0.9입니다.',
           'differences': [{'aspect': '검색 비율', 'usual': '0.1', 'current': '0.9'}]}


def message(text=None, stop_reason='end_turn'):
    content = [] if text is None else [{'type': 'text', 'text': text}]
    return {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-opus-5-5', 'content': content,
            'stop_reason': stop_reason, 'stop_sequence': None, 'usage': {'input_tokens': 900, 'output_tokens': 120}}


def judge_with(handler):
    client = anthropic.Anthropic(api_key='test', max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    return ClaudeJudge('claude-opus-5-5', client)


def answering(body, status=200):
    return judge_with(lambda request: httpx2.Response(status, json=body))


def test_request_and_unusual_verdict():
    seen = {}

    def handler(request):
        seen['body'] = json.loads(request.content)
        seen['beta'] = request.headers['anthropic-beta']
        return httpx2.Response(200, json=message(json.dumps(VERDICT, ensure_ascii=False)))

    outcome = judge_with(handler).judge({'current': {'calls': 12}})
    assert (outcome.result, outcome.verdict) == ('unusual', VERDICT)
    assert (outcome.input_tokens, outcome.output_tokens, outcome.model) == (900, 120, 'claude-opus-5-5')
    body = seen['body']
    assert body['model'] == 'claude-opus-5-5' and body['fallbacks'] == 'default'
    assert 'server-side-fallback-2026-07-01' in seen['beta']
    assert body['output_config']['format']['schema']['required'] == ['unusual', 'severity', 'title', 'reason', 'differences']
    assert json.loads(body['messages'][0]['content']) == {'current': {'calls': 12}}


def test_usual_verdict_and_clipping():
    outcome = answering(message(json.dumps({**VERDICT, 'unusual': False, 'title': 'x' * 200, 'reason': 'y' * 2000,
                                            'differences': VERDICT['differences'] * 5}))).judge({})
    assert outcome.result == 'usual'
    assert (len(outcome.verdict['title']), len(outcome.verdict['reason']), len(outcome.verdict['differences'])) == (80, 600, 3)


@pytest.mark.parametrize('body, result', [
    (message(None, 'refusal'), 'declined'),
    (message('{"unusual": tr', 'max_tokens'), 'invalid'),
    (message('{"unusual": true}'), 'invalid'),
    (message(None), 'invalid'),
])
def test_no_verdict(body, result):
    outcome = answering(body).judge({})
    assert (outcome.result, outcome.verdict) == (result, None)


@pytest.mark.parametrize('status, error', [
    (429, JudgeUnavailable), (500, JudgeUnavailable), (529, JudgeUnavailable),
    (400, JudgeMisconfigured), (401, JudgeMisconfigured), (402, JudgeMisconfigured), (403, JudgeMisconfigured),
    (404, JudgeMisconfigured),
])
def test_http_errors(status, error):
    with pytest.raises(error) as caught:
        answering({'type': 'error', 'error': {'type': 'x', 'message': 'SECRET detail'}}, status).judge({})
    assert 'SECRET' not in str(caught.value)


def test_network_error():
    def broken(request):
        raise httpx2.ConnectError('no network')
    with pytest.raises(JudgeUnavailable):
        judge_with(broken).judge({})


@pytest.mark.parametrize('key', [None, ''])
def test_missing_key(monkeypatch, key, tmp_path):
    for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_PROFILE'):
        monkeypatch.delenv(name, raising=False)
    for name in ('HOME', 'USERPROFILE', 'APPDATA', 'XDG_CONFIG_HOME'):
        monkeypatch.setenv(name, str(tmp_path))  # 개발 PC에 저장된 로그인을 쓰지 않게
    if key is not None:
        monkeypatch.setenv('ANTHROPIC_API_KEY', key)

    def handler(request):  # 키 없이 요청이 나가더라도 외부로는 가지 않는다
        return httpx2.Response(401, json={'type': 'error', 'error': {'type': 'authentication_error', 'message': 'x'}})
    with pytest.raises(JudgeMisconfigured):
        client = anthropic.Anthropic(max_retries=0, http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(handler)))
        ClaudeJudge('claude-opus-5-5', client).judge({})
