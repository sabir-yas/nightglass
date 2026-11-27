# Deployment playbook

How to take a pipeline like this from a demo into one facility. Nightglass itself is not
ready for real patients; see the limitations in the [README](../README.md).

## 1. Before kickoff
- A named clinical owner and a named IT owner at the facility. No owners, no start.
- Signed data sharing and business associate agreements, covering the model provider if
  a model will see patient data.
- EHR access: which API, which resources it really returns, who grants credentials, and
  a test environment.
- Sensor data access: format, delivery time each morning, and who is told when it is late.

## 2. Workflow questions (ask the night staff, not only managers)
- Who sees an alert at the end of a night shift, and where do they look?
- What do they do next, and how do they record that they did it?
- How many tasks per shift can they act on? What happens above that?
- How are comfort-care residents handled? Who decides?
- How and when are room moves, discharges and device swaps recorded?

## 3. Data checks
Run on a few weeks of past data and fix causes before tuning anything.

| Check | Question |
|---|---|
| Identity | Does every sensor record number match exactly one patient? |
| Device assignment | Is it updated when a resident moves, and by whom? |
| Units | What units do temperature and saturation really arrive in? |
| Time | Do all timestamps carry an offset? What happens at a clock change? |
| Coverage | What share of resident-nights would be blocked, and why? |

## 4. Silent period
Run every morning without notifying staff and review the output with clinicians: which
tasks they agree with, which they would ignore, what was missed. Nightglass has no
silent mode yet; it writes tasks to the server it points at, so point it at a copy, or
add a mode that writes only the report.

## 5. Go-live gates
All must be true:
- Thresholds agreed in writing by the clinical owner, in that site's config file.
- A named role receives each kind of task, on every shift, weekends included.
- Expected alert volume is within what staff said they can act on.
- The blocked rate is understood, and someone owns fixing each cause.
- Failure steps are written down and practised:
  - **Model misbehaving:** run with `--llm template`. Scores and routing do not change.
    Notes already written stay; review and correct them by hand.
  - **Run fails:** staff are told that no report arrived and follow their usual rounds.
    Some tasks may already be written. Rerunning is safe and completes the rest.
  - **Rollback:** stop the scheduled run, then close the open tasks it created
    (identifier system `urn:nightglass:task`). Its derived Observations and
    RiskAssessments also remain; mark them entered-in-error.

## 6. First two weeks
Review daily with both owners.

| Watch | Where |
|---|---|
| Tasks per site, night and owner | `nightglass history`, query 1 |
| Blocked rate by cause | `nightglass history`, query 2 |
| Drafts replaced by the template | `nightglass history`, queries 3 and 4 |
| Tasks completed, rejected or left open | Task status in the EHR |
| Staff overrides and complaints | A short conversation each shift |

Agree in advance what pauses the rollout, for example a task sent for the wrong
resident, or staff no longer opening tasks.

## 7. Who to call
Fill in before go-live, with a backup for each.

| Problem | Contact |
|---|---|
| Missing or wrong sensor data | |
| EHR or integration failure | |
| Clinical concern about a task | |
| Privacy or security incident | |
