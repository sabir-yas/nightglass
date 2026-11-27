# Nightglass

A demo pipeline that turns overnight sensor data and synthetic FHIR charts into a
checked, actionable nurse follow-up task in a skilled nursing facility.

A reviewer should be able to understand it in 90 seconds and trust
what it claims.

## Read first
1. `docs/SPEC.md` - behavior and contracts (source of truth)
2. `docs/EVALS.md` - test cases and metrics
3. `docs/TASKS.md` - build order and acceptance criteria

## Hard rules
- Synthetic data only. No real patient data, no scraped records.
- No company's name, logo or branding in code, UI, README or sample data. Never imply
  this is, or replicates, any company's product or model.
- The risk score is a placeholder. Label it "not clinically validated" in the UI,
  README and task descriptions.
- The LLM never computes or changes the score, band, priority or routing. It only
  words a handoff from facts the code produced.
- Never write an LLM handoff to a Task unless it passed the verifier.
- Never report a result that was not produced by a run. No invented metrics, no
  hand-edited reports. Failing cases stay in the report.
- Do not change an expected value in `docs/EVALS.md` to make a test pass. If you think
  a case or the spec is wrong, stop and ask.
- Secrets come from `.env`, which is never committed.
- Do not push, publish, create a remote repo or send any message without asking.

## Stack
- Python 3.11+, `pyproject.toml`, `src/` layout
- pydantic v2, httpx, typer, PyYAML, pytest, ruff
- HAPI FHIR R4 server in Docker (pin the image tag; do not use `latest`)
- Anthropic Python SDK behind a small `LLMClient` interface, plus a replay client
- Streamlit for a read-only viewer

Keep dependencies minimal. No agent framework, vector database or message queue.

## Layout
```
config/sites/        site_a.yaml, site_b.yaml
src/nightglass/
  synth/             scenario and data generator
  fhir/              client, resource builders, in-memory fake
  quality.py         data quality gate
  scoring.py         rules and bands
  facts.py           evidence bundle
  handoff/           llm client, prompt, verifier, template fallback
  routing.py         task create/update
  pipeline.py        orchestration
  evaluation/        eval harness and reports
  history.py         SQL over run reports
  cli.py
app/viewer.py
evals/               cases/, reports/
sql/                 documented queries
tests/
```

## Commands
```
docker compose up -d
pip install -e ".[dev]"
nightglass generate --scenario demo
nightglass load --scenario demo
nightglass run --site site_a --as-of 2026-04-10T06:30:00-06:00
nightglass eval                 # deterministic, offline, no API key
nightglass eval --live          # calls the LLM, costs money
nightglass history              # SQL over saved run reports
pytest
ruff check .
streamlit run app/viewer.py
```

## Working style
- Build one milestone at a time. At the end of each: run tests and lint, show the
  output, say what is unfinished, commit locally, then wait for Yaseer.
- Pass `as_of` explicitly. No `datetime.now()` in pipeline logic.
- Seed all randomness.
- Fail loudly. A failed FHIR write is a non-zero exit, never a silent skip.
- Log patient identifiers by synthetic ID only, to model good PHI habits.
- Every module should be easy to explain. Prefer plain code,
  and note any non-obvious design choice in `docs/DECISIONS.md`.
