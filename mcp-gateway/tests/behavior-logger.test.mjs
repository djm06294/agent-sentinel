import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomUUID } from 'node:crypto';
import { BehaviorLogger, EventOutbox, countRows } from '../dist/behavior-logger.js';
import { loadSqlParser } from '../dist/sql-summary.js';

assert.equal(await loadSqlParser(), true);

const rpc = (id, name = 'execute_sql') => JSON.stringify({jsonrpc:'2.0',id,method:'tools/call',params:{name,arguments:{sql:'SELECT secret FROM private_data'}}});
const reply = (id, result) => JSON.stringify({jsonrpc:'2.0',id,result});
test('correlates reordered numeric/string ids; never forwards arguments or result text', async () => {
  const events = [];
  const logger = new BehaviorLogger('test-session','test-user','test-agent', {enqueue:e=>events.push(e),close:async()=>{}}, ()=>{});
  logger.observe('client_to_server', rpc(1));
  logger.observe('client_to_server', rpc('1'));
  logger.observe('server_to_client', reply('1',{content:[{type:'text',text:'{"success":false,"error":"secret"}'}]}));
  logger.observe('server_to_client', reply(1,{content:[{type:'text',text:'{"success":true,"data":{"password":"secret"}}'}]}));
  logger.observe('server_to_client', reply(1,{}));
  logger.observe('client_to_server', JSON.stringify({jsonrpc:'2.0',id:3,method:'tools/list'}));
  await logger.close();
  assert.equal(events.length,2);
  assert.deepEqual(events.map(e=>e.sequence_no),[1,0]);
  assert.deepEqual(events.map(e=>e.status),['failure','success']);
  assert.equal(events[0].error_code,'TOOL_EXECUTION_FAILED');
  assert.notEqual(events[0].request_id,events[1].request_id);
  assert(!JSON.stringify(events).includes('secret'));
  assert(!JSON.stringify(events).includes('SELECT'));
});
test('RPC/tool errors and interrupted calls cannot be recorded as success', async () => {
  const events=[];
  const logger=new BehaviorLogger('s','u','a',{enqueue:e=>events.push(e),close:async()=>{}},()=>{});
  logger.observe('client_to_server',rpc(1));
  logger.observe('server_to_client',JSON.stringify({jsonrpc:'2.0',id:1,error:{code:-1,message:'secret'}}));
  logger.observe('client_to_server',rpc(2));
  logger.observe('server_to_client',reply(2,{isError:true}));
  logger.observe('client_to_server',rpc(3,'secret-tool?password=abc'));
  await logger.close();
  assert.deepEqual(events.map(e=>e.error_code),['MCP_RPC_ERROR','MCP_TOOL_ERROR','MCP_SESSION_ENDED']);
  assert.equal(events[2].tool_name,'unknown_tool');
  assert(events.every(e=>e.status==='failure'));
});
test('disk outbox survives outage, retries unchanged, handles duplicate and rejected responses', async () => {
  const dir=mkdtempSync(join(tmpdir(),'gateway-outbox-'));
  let status=503;const received=[];
  const server=createServer(async(req,res)=>{
    let text='';for await(const chunk of req)text+=chunk;
    received.push(JSON.parse(text));
    res.writeHead(status,{'Content-Type':'application/json'});
    res.end(JSON.stringify(status===201?{data:{log_id:randomUUID()}}:status===409?{error:{code:'duplicate_log'}}:{error:{code:'test'}}));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const options={url:`http://127.0.0.1:${server.address().port}/api/v1/logs`,dir,retryMs:60000,timeoutMs:200};
  const makeEvent=()=>({request_id:randomUUID(),session_id:'s',sequence_no:0});
  let outbox;
  try {
    outbox=new EventOutbox(options);await outbox.flush();
    const event=makeEvent();outbox.enqueue(event);await outbox.flush();await outbox.close();
    assert(readdirSync(dir).some(f=>f.endsWith('.pending.json')));
    status=201;outbox=new EventOutbox(options);await outbox.flush();await outbox.close();
    assert(!readdirSync(dir).some(f=>f.endsWith('.pending.json')));
    assert(received.every(e=>e.request_id===event.request_id && e.sequence_no===0));
    assert.equal(JSON.parse(readFileSync(join(dir,'receipts.jsonl'),'utf8').trim()).http_status,201);
    status=409;writeFileSync(join(dir,'duplicate.pending.json'),JSON.stringify(makeEvent()));
    outbox=new EventOutbox(options);await outbox.flush();await outbox.close();
    assert(!readdirSync(dir).some(f=>f.endsWith('.pending.json')));
    status=422;writeFileSync(join(dir,'bad.pending.json'),JSON.stringify(makeEvent()));
    outbox=new EventOutbox(options);await outbox.flush();await outbox.close();
    assert(readdirSync(dir).includes('bad.rejected.json'));
  } finally {
    await outbox?.close();
    await new Promise(resolve=>server.close(resolve));
    rmSync(dir,{recursive:true,force:true});
  }
});

// DBHub execute_sql 성공 응답과 같은 모양 (sql은 DBHub가 되돌려 보내는 원문)
const dbhub = (statements) => ({content:[{type:'text',text:JSON.stringify({success:true,data:{statements,source_id:'default'}})}]});
const call = (id, name, args) => JSON.stringify({jsonrpc:'2.0',id,method:'tools/call',params:{name,arguments:args}});

test('행 수: 조회는 받은 행, 쓰기는 바뀐 행 (명세 2절)', () => {
  const rows = (n) => Array.from({length:n}, (_, i) => ({id:i}));
  assert.deepEqual(countRows([{rows:rows(3),count:3}], ['read']), {result_count:3});
  assert.deepEqual(countRows([{rows:[],count:320}], ['delete']), {result_count:0, rows_affected:320});
  assert.deepEqual(countRows([{rows:rows(1),count:1}], ['insert']), {result_count:1, rows_affected:1}); // RETURNING
  assert.deepEqual(countRows([{rows:rows(2),count:2},{rows:[],count:5}], ['read','update']), {result_count:2, rows_affected:5});
  assert.deepEqual(countRows([{rows:[],count:0}], ['ddl']), {result_count:0});
  // 문장 수가 다르면 종류를 모르는 것으로: 행이 없고 count만 있을 때만 바뀐 행으로 센다
  assert.deepEqual(countRows([{rows:rows(2),count:2},{rows:[],count:5}], ['read']), {result_count:2, rows_affected:5});
  assert.deepEqual(countRows([{rows:rows(2),count:2}], undefined), {result_count:2});
  assert.deepEqual(countRows([{rows:'x',count:'7'},{count:-1},null], ['read','delete','read']), {result_count:0, rows_affected:0});
  assert.equal(countRows(undefined, ['read']), undefined);
});

test('SQL 종류·테이블·요청 크기·행 수를 남기고 SQL과 결과는 남기지 않는다', async () => {
  const events = [];
  const logger = new BehaviorLogger('s','u','a',{enqueue:e=>events.push(e),close:async()=>{}},()=>{});
  const args = [
    {sql:'SELECT * FROM customers c JOIN orders o ON o.customer_id = c.id LIMIT 100'},
    {sql:"DELETE FROM logs WHERE note = 'secret-value'"},
    {sql:'SELECT * FROM orders'},
    {sql:'SELEC secret-typo'},
    {object_type:'table', pattern:'cust'},
    {sql:'DROP TABLE users'},
  ];
  const bytes = args.map(a => Buffer.byteLength(JSON.stringify(a)));
  assert.equal(bytes[0], 83); // 명세 3절 예시
  logger.observe('client_to_server', call(1, 'execute_sql', args[0]));
  logger.observe('server_to_client', reply(1, dbhub([{sql:args[0].sql, rows:[{name:'secret-row'},{name:'secret-row'}], count:2}])));
  logger.observe('client_to_server', call(2, 'execute_sql', args[1]));
  logger.observe('server_to_client', reply(2, dbhub([{sql:args[1].sql, rows:[], count:320}])));
  logger.observe('client_to_server', call(3, 'execute_sql', args[2]));
  logger.observe('server_to_client', reply(3, {content:[{type:'text',text:'{"success":false,"error":"secret-error"}'}]}));
  logger.observe('client_to_server', call(4, 'execute_sql', args[3]));
  logger.observe('server_to_client', reply(4, dbhub([])));
  logger.observe('client_to_server', call(5, 'search_objects', args[4]));
  logger.observe('server_to_client', reply(5, {content:[{type:'text',text:'{"success":true,"data":{"objects":["secret-object"]}}'}]}));
  logger.observe('client_to_server', call(6, 'execute_sql', args[5]));
  logger.deny(6, 'NO_MATCHING_POLICY');
  await logger.close();

  const base = {transport:'stdio', resource_type:'service'};
  assert.deepEqual(events.map(e => [e.action, e.status, e.metadata]), [
    ['read', 'success', {...base, request_bytes:bytes[0], tables:['customers','orders'], table_count:2, result_count:2}],
    ['delete', 'success', {...base, request_bytes:bytes[1], tables:['logs'], table_count:1, result_count:0, rows_affected:320}],
    ['read', 'failure', {...base, request_bytes:bytes[2], tables:['orders'], table_count:1}],
    ['unknown', 'success', {...base, request_bytes:bytes[3], result_count:0}],
    ['search', 'success', {...base, request_bytes:bytes[4]}],
    ['ddl', 'denied', {...base, request_bytes:bytes[5], tables:['users'], table_count:1}],
  ]);
  const text = JSON.stringify(events);
  for (const hidden of ['secret', 'SELECT', 'DELETE', 'note']) assert(!text.includes(hidden), hidden);
});

test('접근 게이트 차단 표시(_meta)는 denied와 사유 코드로 기록한다 (형식이 틀리면 POLICY_DENY)', () => {
  const events = [];
  const logger = new BehaviorLogger('s', 'u', 'a', { enqueue: e => events.push(e), close: async () => {} }, () => {});
  const denied = (id, reason) => ({ jsonrpc: '2.0', id, result: { isError: true, content: [{ type: 'text', text: '[Agent Sentinel 차단] …' }],
    _meta: { 'agent-sentinel/denial': { reason } } } });
  logger.observe('client_to_server', call(1, 'execute_sql', { sql: 'UPDATE tasks SET status = 1' }));
  logger.observe('server_to_client', JSON.stringify(denied(1, 'INSUFFICIENT_PERMISSION')));
  logger.observe('client_to_server', call(2, 'execute_sql', { sql: 'GRANT SELECT ON tasks TO x' }));
  logger.observe('server_to_client', JSON.stringify(denied(2, 'bad reason with spaces')));
  assert.deepEqual(events.map(e => [e.status, e.error_code]), [
    ['denied', 'INSUFFICIENT_PERMISSION'],
    ['denied', 'POLICY_DENY'],
  ]);
});

test('차단 표시가 없는 도구 오류는 failure와 MCP_TOOL_ERROR로 기록한다', () => {
  const events = [];
  const logger = new BehaviorLogger('s', 'u', 'a', { enqueue: e => events.push(e), close: async () => {} }, () => {});
  logger.observe('client_to_server', call(3, 'execute_sql', { sql: 'SELECT 1' }));
  logger.observe('server_to_client', JSON.stringify({ jsonrpc: '2.0', id: 3, result: { isError: true, content: [] } }));
  assert.deepEqual([events[0].status, events[0].error_code], ['failure', 'MCP_TOOL_ERROR']);
});
