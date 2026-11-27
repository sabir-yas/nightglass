-- Why drafts were rejected: drafts failing each verifier check
SELECT run.mode,
       f.check_id,
       COUNT(*) AS drafts
FROM draft_failure AS f
JOIN run ON run.id = f.run_id
GROUP BY run.mode, f.check_id
ORDER BY run.mode, drafts DESC, f.check_id;
