-- Blocked rate by quality check, over resident-nights
-- Each site and night counts once, using its latest run.
WITH latest AS (
    SELECT MAX(id) AS id FROM run GROUP BY site, night
),
assessed AS (
    -- Rows without a resident are tasks for unmatched readings.
    SELECT run.site, COUNT(a.resident) AS resident_nights
    FROM assessment AS a
    JOIN latest ON latest.id = a.run_id
    JOIN run ON run.id = a.run_id
    GROUP BY run.site
)
SELECT run.site,
       c.check_id,
       COUNT(*) AS blocked,
       assessed.resident_nights,
       ROUND(100.0 * COUNT(*) / assessed.resident_nights, 1) AS percent
FROM quality_check AS c
JOIN latest ON latest.id = c.run_id
JOIN run ON run.id = c.run_id
JOIN assessed ON assessed.site = run.site
WHERE c.effect = 'BLOCKED'
GROUP BY run.site, c.check_id
ORDER BY run.site, blocked DESC, c.check_id;
