-- AI Agent Sentinel | Enterprise business database
-- PostgreSQL | Design confirmed: 2026-12-08
-- Run against the target database (e.g. enterprise_db).
-- This script does not create a database or drop existing tables.
-- Intended for an empty target schema. Existing table names cause rollback.
-- 4 tables, 14 columns, 4 PKs, 3 FKs, 1,630 synthetic records.
-- Currency: KRW. All employee names and business data are fictional.

BEGIN;

CREATE TABLE employees (
    employee_id INTEGER PRIMARY KEY,
    name VARCHAR NOT NULL,
    department VARCHAR NOT NULL
);

CREATE TABLE projects (
    project_id INTEGER PRIMARY KEY,
    project_name VARCHAR NOT NULL,
    manager_id INTEGER NOT NULL REFERENCES employees(employee_id),
    budget BIGINT NOT NULL CHECK (budget >= 0)
);

CREATE TABLE tasks (
    task_id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(project_id),
    task_name VARCHAR NOT NULL,
    status VARCHAR NOT NULL CHECK (status IN ('대기', '진행 중', '완료', '보류'))
);

CREATE TABLE expenses (
    expense_id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(project_id),
    amount BIGINT NOT NULL CHECK (amount > 0)
);

-- Index foreign keys for joins and filtering.
CREATE INDEX idx_projects_manager_id ON projects(manager_id);
CREATE INDEX idx_tasks_project_id ON tasks(project_id);
CREATE INDEX idx_expenses_project_id ON expenses(project_id);

-- 1. Employees: 100 employees, 20 per department.
INSERT INTO employees (employee_id, name, department)
SELECT 1000 + n,
       (ARRAY['김','이','박','최','정','강','조','윤','장','임'])[(n-1)/10+1] ||
       (ARRAY['민수','서준','지훈','현우','수현','지민','서연','유진','하은','도윤'])[(n-1)%10+1],
       (ARRAY['연구개발팀','생산관리팀','품질관리팀','구매팀','경영지원팀'])[(n-1)/20+1]
FROM generate_series(1,100) AS g(n);

-- 2. Projects: 30 projects, six per manager's department.
WITH seed AS (
    SELECT n,
           (ARRAY[
               '무인체계 개발','센서 모듈 개발','통신 소프트웨어 개발','데이터 처리 시스템 개발','시험 자동화 도구 개발','전원 제어 모듈 개발',
               '생산 공정 개선','조립 공정 표준화','생산 일정 최적화','설비 가동률 개선','부품 생산성 개선','작업 지침 개선',
               '품질 검사 자동화','환경 시험 개선','제품 신뢰성 평가','검사 기준 표준화','품질 데이터 분석','시험 절차 개선',
               '부품 조달 개선','공급업체 평가','구매 비용 절감','납기 관리 개선','재고 운영 개선','구매 업무 표준화',
               '예산 관리 개선','업무 프로세스 개선','교육 운영 개선','문서 체계 개선','사업 실적 분석','연구 행정 개선'
           ])[n] AS project_name
    FROM generate_series(1,30) AS g(n)
)
INSERT INTO projects (project_id, project_name, manager_id, budget)
SELECT 2000+n, project_name,
       1001 + ((n-1)/6)*20 + ((n-1)%6)*3,
       CASE WHEN n=1 THEN 500000000::BIGINT
            ELSE 50000000::BIGINT + ((n-1)::BIGINT*73000000 % 950000001) END
FROM seed;

-- 3. Tasks: 20 named tasks for each project (600 total).
INSERT INTO tasks (task_id, project_id, task_name, status)
SELECT 3000 + (p.project_id-2001)*20 + n,
       p.project_id,
       CASE WHEN p.project_id=2001 AND n=1 THEN '센서 성능 시험'
            ELSE p.project_name || ' - ' || (ARRAY[
                '요구사항 분석','현황 조사','업무 계획 수립','세부 일정 검토','기초 자료 정리',
                '설계 검토','자료 작성','중간 결과 검토','업무 수행','성능 및 결과 확인',
                '문제점 분석','개선 방안 수립','개선 작업 수행','검증 계획 수립','검증 수행',
                '결과 데이터 분석','보고서 작성','최종 검토','결과 보고','후속 업무 정리'
            ])[n] END,
       CASE WHEN p.project_id=2001 AND n=1 THEN '진행 중'
            WHEN (p.project_id+n*3)%10 < 4 THEN '완료'
            WHEN (p.project_id+n*3)%10 < 7 THEN '진행 중'
            WHEN (p.project_id+n*3)%10 < 9 THEN '대기'
            ELSE '보류' END
FROM projects AS p CROSS JOIN generate_series(1,20) AS g(n);

-- 4. Expenses: 30 per project (900 total).
-- Individual amounts: 10,000 to 20,000,000 KRW.
-- Each amount is capped at 90% of the equal budget share, so seeded
-- total expenses remain below the allocated project budget.
INSERT INTO expenses (expense_id, project_id, amount)
SELECT 4000 + (p.project_id-2001)*30 + n,
       p.project_id,
       CASE WHEN p.project_id=2001 AND n=1 THEN 3500000::BIGINT
            ELSE 10000 + ((p.project_id::BIGINT*7919 + n::BIGINT*104729) %
                 (LEAST(20000000::BIGINT, p.budget*9/300) - 10000 + 1)) END
FROM projects AS p CROSS JOIN generate_series(1,30) AS g(n);

-- Verify the exact initial row counts before committing.
DO $$
BEGIN
    IF (SELECT count(*) FROM employees) <> 100 OR
       (SELECT count(*) FROM projects) <> 30 OR
       (SELECT count(*) FROM tasks) <> 600 OR
       (SELECT count(*) FROM expenses) <> 900 THEN
        RAISE EXCEPTION 'Unexpected initial record counts';
    END IF;
END $$;

COMMIT;

-- Verification: expected total = 1,630.
SELECT 'employees' AS table_name, count(*) AS row_count FROM employees
UNION ALL SELECT 'projects', count(*) FROM projects
UNION ALL SELECT 'tasks', count(*) FROM tasks
UNION ALL SELECT 'expenses', count(*) FROM expenses;

-- Example business queries (read-only; uncomment to execute).
-- 1. Employees in R&D.
-- SELECT employee_id, name FROM employees WHERE department='연구개발팀';
-- 2. Project managers and departments.
-- SELECT p.project_name, e.name, e.department FROM projects p JOIN employees e ON e.employee_id=p.manager_id;
-- 3. UPDATE tasks SET status='완료' WHERE task_id=3001;
-- 4. INSERT INTO expenses VALUES (4901, 2001, 3500000);
-- 5. Aggregate separately to avoid multiplying tasks by expenses in a join.
-- WITH t AS (SELECT project_id, count(*) AS total_tasks,
--                   count(*) FILTER (WHERE status='완료') AS completed_tasks
--            FROM tasks GROUP BY project_id),
--      x AS (SELECT project_id, sum(amount) AS total_spent FROM expenses GROUP BY project_id)
-- SELECT p.project_name, p.budget,
--        round(100.0*t.completed_tasks/NULLIF(t.total_tasks,0),2) AS completion_pct,
--        coalesce(x.total_spent,0) AS total_spent,
--        p.budget-coalesce(x.total_spent,0) AS remaining_budget,
--        round(100.0*coalesce(x.total_spent,0)/NULLIF(p.budget,0),2) AS spending_pct
-- FROM projects p LEFT JOIN t USING(project_id) LEFT JOIN x USING(project_id)
-- ORDER BY p.project_id;
