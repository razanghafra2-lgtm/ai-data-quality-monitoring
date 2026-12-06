-- DataPulse governance analytics. Portable SQL (runs on SQLite and PostgreSQL).
-- Every query filters on workspace_id: workspaces are the isolation boundary.
-- Verified against the demo database by scripts/check_sql.py (results in docs/results/sql_check.txt).

-- Q1. Latest score per dataset, with change versus the previous assessment (window functions)
WITH ranked AS (
  SELECT dataset_name, created_at, overall_score, band, n_critical,
         ROW_NUMBER() OVER (PARTITION BY dataset_name ORDER BY created_at DESC) AS rn,
         LAG(overall_score) OVER (PARTITION BY dataset_name ORDER BY created_at) AS prev_score
  FROM assessments
  WHERE workspace_id = 'demo' AND label = 'original'
)
SELECT dataset_name, overall_score, band, n_critical,
       ROUND(overall_score - prev_score, 2) AS change_vs_previous
FROM ranked WHERE rn = 1
ORDER BY overall_score;

-- Q2. Which checks cause the most affected rows across the latest assessments? (Pareto of root causes)
WITH latest AS (
  SELECT MAX(id) AS id FROM assessments
  WHERE workspace_id = 'demo' AND label = 'original'
  GROUP BY dataset_name
)
SELECT i."check", i.dimension, COUNT(*) AS findings, SUM(i.affected_count) AS affected_rows,
       SUM(CASE WHEN i.severity IN ('Critical', 'High') THEN 1 ELSE 0 END) AS critical_or_high
FROM issues i JOIN latest l ON l.id = i.assessment_id
WHERE i.scored = TRUE
GROUP BY i."check", i.dimension
ORDER BY affected_rows DESC
LIMIT 10;

-- Q3. Severity mix per dataset in the latest assessment (conditional aggregation / pivot)
WITH latest AS (
  SELECT MAX(id) AS id, dataset_name FROM assessments
  WHERE workspace_id = 'demo' AND label = 'original' GROUP BY dataset_name
)
SELECT l.dataset_name,
       SUM(CASE WHEN severity = 'Critical' THEN 1 ELSE 0 END) AS critical,
       SUM(CASE WHEN severity = 'High'     THEN 1 ELSE 0 END) AS high,
       SUM(CASE WHEN severity = 'Medium'   THEN 1 ELSE 0 END) AS medium,
       SUM(CASE WHEN severity = 'Low'      THEN 1 ELSE 0 END) AS low
FROM issues i JOIN latest l ON l.id = i.assessment_id
GROUP BY l.dataset_name
ORDER BY critical DESC, high DESC;

-- Q4. Columns that are problematic in every assessment of a dataset (persistent defects)
SELECT a.dataset_name, i.column_name, COUNT(DISTINCT a.id) AS assessments_with_issue,
       (SELECT COUNT(*) FROM assessments a2
         WHERE a2.workspace_id = 'demo' AND a2.dataset_name = a.dataset_name AND a2.label = 'original') AS total_assessments
FROM issues i JOIN assessments a ON a.id = i.assessment_id
WHERE a.workspace_id = 'demo' AND a.label = 'original' AND i.scored = TRUE AND i.column_name IS NOT NULL
GROUP BY a.dataset_name, i.column_name
HAVING COUNT(DISTINCT a.id) = (SELECT COUNT(*) FROM assessments a3
                               WHERE a3.workspace_id = 'demo' AND a3.dataset_name = a.dataset_name
                                 AND a3.label = 'original')
ORDER BY a.dataset_name, i.column_name;

-- Q5. Monthly quality trend across the whole portfolio (row-weighted average score)
SELECT SUBSTR(CAST(created_at AS TEXT), 1, 7) AS month,
       COUNT(*) AS assessments,
       ROUND(CAST(SUM(overall_score * n_rows) / SUM(n_rows) AS NUMERIC), 2) AS row_weighted_score,
       SUM(n_critical) AS critical_findings
FROM assessments
WHERE workspace_id = 'demo' AND label = 'original'
GROUP BY SUBSTR(CAST(created_at AS TEXT), 1, 7)
ORDER BY month;

-- Q6. Effect of cleaning runs (before/after score and data loss)
SELECT c.id, a.dataset_name, c.rows_before, c.rows_after,
       ROUND(CAST(100.0 * (c.rows_before - c.rows_after) / c.rows_before AS NUMERIC), 2) AS pct_rows_removed,
       c.cells_changed, c.score_before, c.score_after,
       ROUND(CAST(c.score_after - c.score_before AS NUMERIC), 2) AS score_gain
FROM cleaning_runs c JOIN assessments a ON a.id = c.source_assessment_id
WHERE c.workspace_id = 'demo'
ORDER BY c.created_at DESC;
