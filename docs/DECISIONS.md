# Decisions

- **HAPI image pinned to `v8.12.0-2`.** A release that had been out for a while was
  preferred over `v9.0.0-1`, a new major version published the day before this choice.
- **FHIR port bound to localhost.** The demo server has no authentication.
- **No database volume.** A recreated container starts empty, and loads are idempotent.
- **`tzdata` dependency.** Windows has no system time zone database for `zoneinfo`.
- **Dependencies are added at the milestone that first uses them.**
- **Demo night is 2026-04-10.** It keeps the 7-night baseline clear of the daylight
  saving change on 2026-03-08. The window length is still computed, not assumed.
- **Limitations text is written by code.** An honest "not a diagnosis" from a model
  would fail the diagnostic-language check, so verifier rule V8 was removed.

## Data and FHIR (M1)

- **Exact medians by construction.** Noise is generated in pairs around the target, in
  tenths, so the nightly median equals the scenario value with no tuning.
- **Night windows are computed in UTC.** Python subtracts two same-zone datetimes by
  wall clock, which would hide the 420 and 540 minute nights.
- **Halves round up, via `Decimal`.** `round(20.05, 1)` gives 20.0.
- **The fake is an HTTP transport**, not a second client, so tests run the real client.
- **Resources load one at a time in dependency order**, with references rewritten to
  server ids. Simpler to follow than a transaction bundle; a partial load is repaired by
  running it again.
- **Loads never update.** Recreate the server (`docker compose down`) after editing a
  scenario.
- **Chart notes are `Observation.valueString`** with code `chart-note`.
- **`class` on Encounter is `IMP`** (inpatient), a required R4 field.

## Quality gate (M2)

- **Cases run the real path offline:** scenario, resources, fake FHIR, reader, gate.
- **An offset-less timestamp is charged to the night its wall clock suggests**, and to
  tonight otherwise, so one old bad row does not degrade every later run.
- **Coverage counts distinct minutes.** Duplicated uploads cannot inflate it.
- **A prior night is any night with readings.** The baseline takes the 7 most recent
  usable ones; there is no age limit.
- **Identity matching ignores case and surrounding spaces**, which is stricter.
- **Motion outside 0-100 is left out of the motion mean** without discarding the minute.

## Scoring and facts (M3)

- **Scoring and fact building refuse blocked residents** by raising, so a later caller
  cannot score bad data by forgetting to check.
- **The motion ratio has a tiny tolerance.** Exactly 0.5 can compute as
  0.49999999999999994.
- **Deltas are computed from the rounded values shown**, so the numbers in a handoff add
  up.
- **Movement facts are included** beside breathing rate, so a claim about R4 can cite
  them.
- **The previous night appears whenever it is usable**, not only when R2 fires.
- **Chart text goes in a note fact's `value`, never its `label`.** The verifier trusts
  labels, so a note cannot whitelist a diagnosis or a number. Condition names are in
  labels, as the spec intends.

## Handoff (M5)

- **The model only rewords.** It sees the fact bundle and nothing else, and its output
  is thrown away unless every check passes.
- **V9 rejects reassurance and negation.** A handoff exists because something needs a
  look, so "stable" is never right, and word checks cannot tell "risen" from "not
  risen". A false rejection costs one retry and then a correct template.
- **Plain characters only.** Look-alike letters and invisible characters would slip past
  word patterns; a line break could forge a section of the task note.
- **The template passes the same verifier** at run time. If it ever fails, the run stops.
- **Limitations are written by code**, so a model cannot omit or soften them.
- **Structured outputs, no temperature, low effort.** The task is short rewording.
- **Server-side refusal fallback is on** (`fallbacks="default"`). A declined request may
  be answered by another model; the served model is recorded with every draft.
- **Replay drafts are hand-written** and labelled as such on the task and in the viewer.

## Routing (M4)

- **Decisions are separate from writes.** `routing.plan` is a pure function, which makes
  every dedupe rule easy to test.
- **Any unfinished status counts as open**, so a task someone put on hold is not
  duplicated. Any finished one covering the same night blocks a repeat.
- **Updates are version-checked.** If a nurse changed the task during a run, the run
  fails instead of overwriting them.
- **The handoff is generated only when a task will be written**, so reruns cost nothing.
- **Derived Observations are keyed on their value.** Corrected data creates a new one,
  so an old claim never points at a changed number.
- **A failed write stops the run** with no report. Rerunning finishes the job.
- **Run reports use synthetic ids only**, and never the record number.

## Evaluation (M6)

- **Cases run the shipped pipeline** against the fake server; only the network is faked.
- **A crashing case is a failed case** in the report, never a lost report.
- **The commit hash is marked** when the source differs from it.
- **Live runs refuse to overwrite labels** in `review.csv`, checked before any spend.
- **A wrong key or model stops the run.** Timeouts and refusals are results and are
  reported.
- **Unknown model prices are not guessed.**

## Gaps found after the first spec, now covered

- **DQ11 unassigned device.** Scoring one person on another's breathing is the worst
  failure this pipeline could have, so it blocks.
- **DQ12 conflicting minutes** are dropped rather than picking one. Exact repeats are
  harmless and ignored.
- **DQ13 saturation range is 50-100.** Wide on purpose: a truly low value must never be
  thrown away as noise. The check is aimed at fractions and wrong units.
- **Baselines expire after 14 days.** A "usual" from last month may not be usual now.
- **DQ14 unmatched readings** raise a task with no patient, so someone is told.
- **Shared record numbers** are separated by device assignment, so DQ06 is not buried
  under the mixed-data checks it causes.

## Still not covered

- A DQ05 or DQ13 warning on a resident whose score needs no task appears only in the run
  report.
- A device assigned correctly in the system but physically on the wrong bed looks valid.
- Slow sensor drift across weeks would move the baseline with it.
