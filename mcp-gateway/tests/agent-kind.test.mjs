import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { AgentIdentity, UNKNOWN_AGENT, agentKindFromClientName } from '../dist/agent-kind.js';

const init = (clientInfo) =>
  JSON.stringify({ jsonrpc: '2.0', id: 0, method: 'initialize', params: { protocolVersion: '2025-06-18', clientInfo } });

test('클라이언트 이름으로 에이전트 종류를 고른다', () => {
  assert.equal(agentKindFromClientName('claude-code'), 'claude_code');
  assert.equal(agentKindFromClientName('Claude Code'), 'claude_code');
  assert.equal(agentKindFromClientName('cursor-vscode'), 'cursor');
  assert.equal(agentKindFromClientName('codex-mcp-client'), 'codex');
  assert.equal(agentKindFromClientName('some-other-client'), undefined);
  assert.equal(agentKindFromClientName(undefined), undefined);
});

test('initialize를 보면 종류를 정하고, 모르는 클라이언트는 unknown_agent', () => {
  const seen = [];
  const agent = new AgentIdentity(undefined, (id, name) => seen.push([id, name]));
  assert.equal(agent.id, UNKNOWN_AGENT);

  agent.observe('not json');
  agent.observe(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list' }));
  assert.equal(seen.length, 0);

  agent.observe(init({ name: 'claude-code', version: '2.0.0' }));
  assert.equal(agent.id, 'claude_code');

  agent.observe(init({ name: 'x'.repeat(500) }));
  agent.observe(init(undefined));
  assert.equal(agent.id, UNKNOWN_AGENT);
  assert.deepEqual(seen.map(([id]) => id), ['claude_code', UNKNOWN_AGENT, UNKNOWN_AGENT]);
  assert.equal(seen[1][1].length, 64); // 로그에는 앞부분만 남긴다
  assert.equal(seen[2][1], '(none)');
});

test('server/discover의 _meta clientInfo로도 에이전트 종류를 정한다', () => {
  const discover = (clientInfo) => JSON.stringify({ jsonrpc: '2.0', id: 'server-discover-probe-1', method: 'server/discover',
    params: { _meta: { 'io.modelcontextprotocol/clientInfo': clientInfo } } });
  const agent = new AgentIdentity(undefined);
  agent.observe(discover({ name: 'claude-code', version: '2.1.337' }));
  assert.equal(agent.id, 'claude_code');
  agent.observe(discover(undefined));
  assert.equal(agent.id, UNKNOWN_AGENT);
});

test('GATEWAY_AGENT_ID로 고정하면 initialize를 무시한다', () => {
  const agent = new AgentIdentity('cursor', () => assert.fail('고정 값은 바뀌지 않아야 함'));
  agent.observe(init({ name: 'claude-code' }));
  assert.equal(agent.id, 'cursor');
});

