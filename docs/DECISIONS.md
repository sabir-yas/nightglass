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

## Known gaps in the spec

Not covered by DQ01-DQ10. Each would need a rule before real use.

- Readings from a device not assigned to that resident are accepted.
- Two different values for the same minute are not reported; the first is kept.
- Oxygen saturation has no plausibility range or unit check.
- A baseline can be arbitrarily old after a long absence of data.
- Readings whose MRN matches no patient are listed by the gate but raise no task.
