-- Fallback rate: handoffs where a draft source was used but the template had to stand in
SELECT run.site,
       run.mode,
       COUNT(*) AS handoffs,
       SUM(a.handoff_source = 'template') AS fell_back,
       ROUND(100.0 * SUM(a.handoff_source = 'template') / COUNT(*), 1) AS percent
FROM assessment AS a
JOIN run ON run.id = a.run_id
WHERE a.handoff_source IS NOT NULL
  AND run.mode <> 'template'
GROUP BY run.site, run.mode
ORDER BY run.site, run.mode;
