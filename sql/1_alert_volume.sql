-- Alert volume: tasks written per site, night, priority and owner
-- Reruns that changed nothing are not alerts, so only creates and updates count.
SELECT run.site,
       run.night,
       a.task_kind AS kind,
       a.priority,
       a.owner,
       COUNT(*) AS tasks_written
FROM assessment AS a
JOIN run ON run.id = a.run_id
WHERE a.task_action IN ('create', 'update')
GROUP BY run.site, run.night, a.task_kind, a.priority, a.owner
ORDER BY run.site, run.night, a.task_kind, a.priority DESC, a.owner;
