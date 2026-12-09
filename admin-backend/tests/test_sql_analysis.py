"""SQL 분석 (서버): 쿼리 종류와 테이블별 종류 (명세 A-8 표)."""
import pytest

from admin_api.sql_analysis import analyze


def tables(sql):
    return [(t.table, t.kind) for t in analyze(sql).tables]


@pytest.mark.parametrize('sql,action,expected_tables', [
    ('SELECT * FROM employees', 'read', [('public.employees', 'read')]),
    ('SELECT e.name FROM employees e JOIN projects p ON e.employee_id = p.manager_id', 'read',
     [('public.employees', 'read'), ('public.projects', 'read')]),
    ("UPDATE tasks SET status='완료' WHERE task_id=3001", 'update', [('public.tasks', 'update')]),
    ('INSERT INTO expenses SELECT 1, 2, 3 FROM projects', 'insert',
     [('public.expenses', 'insert'), ('public.projects', 'read')]),
    ('DELETE FROM tasks USING projects WHERE tasks.project_id = projects.project_id', 'delete',
     [('public.projects', 'read'), ('public.tasks', 'delete')]),
    ('WITH d AS (DELETE FROM tasks RETURNING *) SELECT * FROM d', 'delete', [('public.tasks', 'delete')]),
    ('TRUNCATE tasks', 'ddl', [('public.tasks', 'ddl')]),
    ('DROP TABLE public.expenses', 'ddl', [('public.expenses', 'ddl')]),
    ('SELECT * INTO t2 FROM tasks', 'ddl', [('public.t2', 'ddl'), ('public.tasks', 'read')]),
    ('EXPLAIN SELECT * FROM tasks', 'read', [('public.tasks', 'read')]),
    ('EXPLAIN ANALYZE DELETE FROM tasks', 'delete', [('public.tasks', 'delete')]),
    ('GRANT SELECT ON tasks TO x', 'privilege', [('public.tasks', 'read')]),
    ('SET search_path = evil', 'other', []),
    ("SELECT set_config('role','x',false)", 'privilege', []),
    ('COPY tasks TO STDOUT', 'copy', [('public.tasks', 'read')]),
    ('SELECT 1; DROP TABLE tasks', 'ddl', [('public.tasks', 'ddl')]),
    ('SELEC * FORM x', 'unknown', []),
    ('SELECT * FROM "Employees"', 'read', [('other', 'read')]),
])
def test_spec_table(sql, action, expected_tables):
    result = analyze(sql)
    assert result.action == action
    if expected_tables is not None:
        assert [(t.table, t.kind) for t in result.tables] == expected_tables


def test_over_100kb_is_unknown():
    assert analyze('SELECT ' + 'a,' * 60000 + 'b FROM t').action == 'unknown'


def test_non_string_is_unknown():
    assert analyze(None).action == 'unknown'
    assert analyze('').action == 'unknown'


def test_transaction_control_is_other():
    assert analyze('BEGIN').action == 'other'


def test_explain_without_analyze_does_not_execute_writes():
    assert analyze('EXPLAIN DELETE FROM tasks').action == 'read'
    assert tables('EXPLAIN DELETE FROM tasks') == [('public.tasks', 'read')]


def test_cte_name_is_not_a_table_inside_its_scope():
    assert tables('WITH d AS (SELECT * FROM tasks) SELECT * FROM d') == [('public.tasks', 'read')]


def test_cte_name_does_not_hide_a_real_table_outside_its_scope():
    # 바깥의 employees는 실제 테이블이다. CTE 이름과 같아도 가려지면 안 된다 (PC 쪽 분류의 우회 경로)
    sql = 'SELECT (WITH employees AS (SELECT 1) SELECT * FROM employees) FROM employees'
    assert ('public.employees', 'read') in tables(sql)


def test_later_cte_is_not_visible_to_earlier_one_without_recursive():
    # b는 선언이 뒤에 있으므로 a 안의 b는 실제 테이블이다
    assert ('public.b', 'read') in tables('WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a')


def test_merge_takes_the_riskiest_clause_and_reads_source():
    sql = ("MERGE INTO tasks t USING projects p ON t.project_id = p.project_id "
           "WHEN MATCHED THEN UPDATE SET status = '완료' WHEN NOT MATCHED THEN INSERT (task_id) VALUES (1)")
    result = analyze(sql)
    assert result.action == 'update'
    assert [(t.table, t.kind) for t in result.tables] == [('public.projects', 'read'), ('public.tasks', 'update')]


def test_set_role_is_privilege_and_set_config_with_variable_name_is_privilege():
    assert analyze('SET ROLE evil').action == 'privilege'
    assert analyze("SELECT set_config(current_setting('x'), 'y', false)").action == 'privilege'


def test_unknown_statement_kind_is_blocked_as_other():
    assert analyze('DO $$ BEGIN PERFORM 1; END $$').action == 'other'
