import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MAX_SQL_BYTES, loadSqlParser, summarizeSql, summarizeToolCall } from '../dist/sql-summary.js';

// 분석기를 불러오기 전에는 모두 unknown이어야 한다 (불러오기에 실패한 경우와 같음).
const beforeLoad = summarizeSql('SELECT 1');
assert.equal(await loadSqlParser(), true);

const kind = (sql) => summarizeSql(sql).action;
const tables = (sql) => {
  const { tables, tableCount } = summarizeSql(sql);
  return { tables, tableCount };
};

test('분석기를 불러오기 전에는 unknown', () => {
  assert.deepEqual(beforeLoad, { action: 'unknown', statements: [], tables: [], tableCount: 0 });
});

test('문장 종류 (명세 2절 표)', () => {
  const cases = {
    read: [
      'SELECT * FROM t',
      'VALUES (1), (2)',
      'SHOW search_path',
      'EXPLAIN SELECT * FROM t',
      'EXPLAIN DELETE FROM t',
      'COPY t TO STDOUT',
      'COPY (SELECT * FROM t) TO STDOUT',
    ],
    insert: [
      'INSERT INTO t VALUES (1)',
      'COPY t FROM STDIN',
      'MERGE INTO t USING s ON t.id = s.id WHEN NOT MATCHED THEN INSERT VALUES (s.id)',
    ],
    update: ['UPDATE t SET a = 1', 'MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN UPDATE SET a = s.a'],
    delete: [
      'DELETE FROM t',
      'MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN DELETE WHEN NOT MATCHED THEN INSERT VALUES (s.id)',
    ],
    ddl: [
      'TRUNCATE t', // 구조 변경으로 분류 (D-4)
      'CREATE TABLE t (id int)',
      'ALTER TABLE t ADD COLUMN b int',
      'DROP TABLE t',
      'SELECT * INTO t2 FROM t',
      'CREATE INDEX i ON t (a)',
      'CREATE VIEW v AS SELECT 1',
      'CREATE TABLE t2 AS SELECT * FROM t',
      'CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$',
    ],
    privilege: [
      'GRANT SELECT ON t TO bob',
      'REVOKE ALL ON t FROM bob',
      'CREATE ROLE bob',
      'ALTER ROLE bob SUPERUSER',
      'SET ROLE admin',
      'RESET ROLE',
      'ALTER TABLE t OWNER TO bob',
      "SELECT set_config('role', 'admin', false)",
      "SELECT * FROM t WHERE set_config('session_authorization', 'bob', false) IS NOT NULL",
      "SELECT set_config(name, 'x', false) FROM settings", // 무엇을 바꾸는지 모름
    ],
    other: [
      'BEGIN',
      'SET search_path = public',
      'CALL p()',
      "DO $$ BEGIN DELETE FROM t; END $$",
      "COPY t TO '/tmp/t.csv'",
      "COPY t TO PROGRAM 'cat'",
      'VACUUM t',
      "SELECT set_config('search_path', 'x', false)",
    ],
  };
  for (const [expected, sqls] of Object.entries(cases)) {
    for (const sql of sqls) assert.equal(kind(sql), expected, sql);
  }
});

test('여러 문장이면 문장별 종류를 남기고 가장 위험한 것을 고른다', () => {
  assert.deepEqual(summarizeSql('SELECT 1; UPDATE t SET a = 1').statements, ['read', 'update']);
  assert.equal(kind('SELECT 1; UPDATE t SET a = 1'), 'update');
  assert.equal(kind('INSERT INTO t VALUES (1); DELETE FROM t'), 'delete');
  assert.equal(kind('DELETE FROM t; CREATE TABLE u (id int)'), 'ddl');
  assert.equal(kind('DROP TABLE t; GRANT SELECT ON u TO bob'), 'privilege');
  assert.equal(kind('BEGIN; SELECT 1; COMMIT'), 'other');
});

test('CTE·EXPLAIN ANALYZE·PREPARE 안의 쓰기를 찾는다', () => {
  assert.equal(kind('WITH d AS (DELETE FROM logs RETURNING *) SELECT count(*) FROM d'), 'delete');
  assert.equal(kind('WITH x AS (UPDATE b SET c = 1 RETURNING *) INSERT INTO a SELECT * FROM x'), 'update');
  assert.equal(kind('SELECT * FROM t WHERE id IN (SELECT id FROM u)'), 'read');
  assert.equal(kind('EXPLAIN ANALYZE DELETE FROM logs'), 'delete');
  assert.equal(kind('EXPLAIN (ANALYZE, BUFFERS) UPDATE t SET a = 1'), 'update');
  assert.equal(kind('EXPLAIN (ANALYZE true) DELETE FROM logs'), 'delete');
  assert.equal(kind('EXPLAIN (ANALYZE false) DELETE FROM logs'), 'read');
  assert.equal(kind('EXPLAIN (ANALYZE off) DELETE FROM logs'), 'read');
  assert.equal(kind('PREPARE p AS DELETE FROM t'), 'delete');
});

test('분석하지 못하면 unknown', () => {
  for (const sql of ['SELEC * FROM t', 'SELECT * FROM', '', '   ', '-- 주석만', ';', 'SELECT 1; DELET FROM t']) {
    assert.deepEqual(summarizeSql(sql), { action: 'unknown', statements: [], tables: [], tableCount: 0 }, sql);
  }
  for (const value of [undefined, null, 42, { sql: 'SELECT 1' }]) assert.equal(kind(value), 'unknown');
});

test('크기 제한: 100,000바이트를 넘으면 분석하지 않는다', () => {
  const pad = (bytes) => 'SELECT 1 -- ' + 'x'.repeat(bytes - 'SELECT 1 -- '.length);
  assert.equal(kind(pad(MAX_SQL_BYTES)), 'read');
  assert.equal(kind(pad(MAX_SQL_BYTES + 1)), 'unknown');
  // 글자 수가 아니라 UTF-8 바이트로 센다 (한글 1자 = 3바이트)
  assert.equal(kind(`SELECT '${'가'.repeat(34_000)}'`), 'unknown');
});

test('아주 깊은 SQL도 예외 없이 처리하고, 다음 분석은 정상이다', () => {
  const deep = 'SELECT ' + '('.repeat(20_000) + '1' + ')'.repeat(20_000);
  assert.doesNotThrow(() => summarizeSql(deep));
  assert.equal(kind('SELECT 1'), 'read');
});

test('테이블: JOIN·서브쿼리·스키마·쓰기 대상', () => {
  assert.deepEqual(tables('SELECT * FROM customers c JOIN orders o ON o.customer_id = c.id LIMIT 100'), {
    tables: ['customers', 'orders'],
    tableCount: 2,
  });
  assert.deepEqual(tables('SELECT * FROM a WHERE id IN (SELECT a_id FROM b)').tables, ['a', 'b']);
  assert.deepEqual(tables('SELECT * FROM sales.orders').tables, ['sales.orders']);
  assert.deepEqual(tables('SELECT * FROM mydb.sales.orders').tables, ['sales.orders']);
  assert.deepEqual(tables('INSERT INTO a SELECT * FROM b').tables, ['a', 'b']);
  assert.deepEqual(tables('UPDATE a SET x = b.x FROM b WHERE a.id = b.id').tables.sort(), ['a', 'b']);
  assert.deepEqual(tables('TRUNCATE a, b').tables, ['a', 'b']);
  assert.deepEqual(tables('GRANT SELECT ON t TO bob').tables, ['t']);
  assert.deepEqual(tables('SELECT * INTO newt FROM t').tables.sort(), ['newt', 't']);
  assert.deepEqual(tables('DROP TABLE public.users, b'), { tables: ['public.users', 'b'], tableCount: 2 });
  assert.deepEqual(tables('DROP INDEX i'), { tables: [], tableCount: 0 });
  assert.deepEqual(tables('SELECT 1'), { tables: [], tableCount: 0 });
  assert.deepEqual(tables('SELECT * FROM a; SELECT * FROM b, a'), { tables: ['a', 'b'], tableCount: 2 });
});

test('테이블: CTE 이름은 빼고, 중복은 한 번만', () => {
  assert.deepEqual(tables('WITH recent AS (SELECT * FROM orders) SELECT * FROM recent').tables, ['orders']);
  // 쓰기 대상은 CTE와 이름이 같아도 실제 테이블이다
  assert.deepEqual(tables('WITH logs AS (SELECT 1) DELETE FROM logs').tables, ['logs']);
  // 스키마를 붙이면 CTE가 아니다
  assert.deepEqual(tables('WITH t AS (SELECT 1) SELECT * FROM t, public.t').tables, ['public.t']);
  assert.deepEqual(tables('SELECT * FROM a JOIN a AS a2 ON true'), { tables: ['a'], tableCount: 1 });
});

test('테이블: 최대 10개·600바이트, 전체 수는 따로 센다', () => {
  const many = Array.from({ length: 12 }, (_, i) => `t${i + 1}`);
  assert.deepEqual(tables(`SELECT * FROM ${many.join(', ')}`), { tables: many.slice(0, 10), tableCount: 12 });

  const long = Array.from({ length: 12 }, (_, i) => `t${String(i).padStart(2, '0')}_${'x'.repeat(59)}`); // 63자
  const result = tables(`SELECT * FROM ${long.join(', ')}`);
  assert.deepEqual(result, { tables: long.slice(0, 9), tableCount: 12 }); // 9 × 63 = 567, 10번째는 630
  assert.ok(result.tables.join('').length <= 600);
});

test('이름 규칙 밖은 other로 남긴다', () => {
  assert.deepEqual(tables('SELECT * FROM "Weird Name"'), { tables: ['other'], tableCount: 1 });
  assert.deepEqual(tables('SELECT * FROM "고객"').tables, ['other']);
  assert.deepEqual(tables('SELECT * FROM "Orders"').tables, ['other']);
  assert.deepEqual(tables('SELECT * FROM "a; DROP TABLE x"').tables, ['other']);
  assert.deepEqual(tables('SELECT * FROM sales."Big Table"').tables, ['other']);
  assert.deepEqual(tables('SELECT * FROM "A", "B", c'), { tables: ['other', 'c'], tableCount: 3 });
  // 따옴표 없이 쓴 이름은 소문자로 바뀌므로 규칙에 맞는다
  assert.deepEqual(tables('SELECT * FROM Orders').tables, ['orders']);
});

test('SQL의 값·주석·문자열은 결과에 들어가지 않는다', () => {
  const secret = 's3cr3t_value';
  const sqls = [
    `SELECT * FROM users WHERE password = '${secret}'`,
    `SELECT * FROM users /* ${secret} */`,
    `SELECT * FROM users WHERE password = '${secret}' AND`, // 문법 오류
    `SELECT ${secret}(1)`,
    `SELECT * FROM users u WHERE u.${secret} = 1`,
  ];
  for (const sql of sqls) {
    assert.ok(!JSON.stringify(summarizeSql(sql)).includes(secret), sql);
    assert.ok(!JSON.stringify(summarizeToolCall('execute_sql', { sql })).includes(secret), sql);
  }
});

test('도구 호출 요약: 종류와 요청 크기', () => {
  const args = { sql: 'SELECT * FROM customers c JOIN orders o ON o.customer_id = c.id LIMIT 100' };
  const summary = summarizeToolCall('execute_sql', args);
  assert.equal(summary.action, 'read');
  assert.equal(summary.requestBytes, 83); // 명세 3절 예시
  assert.deepEqual(summary.sql.tables, ['customers', 'orders']);

  assert.deepEqual(summarizeToolCall('search_objects', { pattern: 'cust' }), { action: 'search', requestBytes: 18 });
  assert.deepEqual(summarizeToolCall('health_check', undefined), { action: 'tool_call', requestBytes: 2 });
  assert.deepEqual(summarizeToolCall('execute_sql', {}), { action: 'unknown', requestBytes: 2 });
  assert.deepEqual(summarizeToolCall('execute_sql', { sql: 1 }), { action: 'unknown', requestBytes: 9 });
  // 여러 DB를 연결해 이름이 바뀐 도구는 분석하지 않는다 (명세 8절)
  assert.equal(summarizeToolCall('execute_sql_prod', { sql: 'DELETE FROM t' }).action, 'tool_call');
  assert.equal(summarizeToolCall('execute_sql', { sql: "SELECT '가'" }).requestBytes, 22);
});

test('분석 시간 (명세 7절 7번)', (t) => {
  const sql = 'SELECT * FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.region = $1 LIMIT 100';
  const runs = 2000;
  const start = performance.now();
  for (let i = 0; i < runs; i++) summarizeSql(sql);
  const perCall = (performance.now() - start) / runs;
  t.diagnostic(`일반 SQL 1건 분석 평균 ${perCall.toFixed(3)} ms`);
  assert.ok(perCall < 5, `${perCall} ms`);
});
