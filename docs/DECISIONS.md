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
