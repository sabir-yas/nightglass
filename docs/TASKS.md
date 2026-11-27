# Milestones

Do them in order. Stop after each for review.

| # | Milestone | Done when | Day |
|---|---|---|---|
| M0 | Scaffold: pyproject, layout, ruff, pytest, docker compose, config loader | server answers `/fhir/metadata`; both site YAMLs load; unknown key is rejected | Fri |
| M1 | Synthetic generator, resource builders, FHIR client and in-memory fake, loader | demo scenario loads twice with no duplicates; generated medians match targets | Fri-Sat |
| M2 | Nightly values and quality gate | Q01-Q14 gate results pass | Sat |
| M3 | Scoring and facts | S01-S08 pass; boundaries covered | Sat |
| M4 | Routing, RiskAssessment, Task, run report | W01-W06 pass against fake; one integration test against HAPI | Sun |
| M5 | Verifier, template, LLM and replay clients, retry and fallback | H01-H12 behave as listed; no network in tests | Sun |
| M6 | Eval runner, reports, live run, review sheet | 39/39 or failures documented; live report committed; Yaseer labels review.csv | Mon |
| M7 | Viewer, README, playbook, video script | fresh clone follows README to a working demo | Mon |
| M8 | Final check | checklist below | Tue |

## M8 checklist
- [ ] Fresh clone, empty Docker volume: README commands work
- [ ] `pytest` and `ruff check .` clean
- [ ] Every README number traces to a committed report
- [ ] Search all tracked files for company names; there should be none
- [ ] No `.env`, keys or personal data in git history
- [ ] Limitations section present
- [ ] A reviewer with fresh context reads README against code and lists overclaims
- [ ] The author can explain the quality gate, scoring and verifier without notes
