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
