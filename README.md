# Nightglass

Nightglass turns overnight sensor data and FHIR charts into a checked follow-up task for
a nurse in a skilled nursing facility.

> **Synthetic data only. The risk score is a demo placeholder, not clinically validated.**
> This is a portfolio project, not a medical device.

![Viewer showing one escalated resident: breathing trend, quality checks, rules fired](docs/images/viewer.png)

## How it works

```mermaid
flowchart LR
    chart[Synthetic charts<br/>FHIR R4 server] --> gate
    sensor[Overnight sensor CSV] --> gate{Quality gate<br/>DQ01-DQ14}
    gate -- blocked --> fix[Data-quality task<br/>no score, no model]
    gate -- usable --> score[Rules and bands<br/>from site config] --> facts[Fact bundle<br/>every fact has a source]
    facts --> draft[Language model<br/>words the handoff] --> verify{Verifier}
    verify -- fails twice --> template[Template written by code]
    verify -- passes --> task[FHIR Task]
    template --> task
```

Code decides the score, band, priority and recipient. The model only words a handoff
from facts the code produced, and nothing it writes reaches a task unless it passes a
deterministic verifier. Without a model, a code-written template does the same job, so
the demo needs no API key.

## What the demo shows

| Situation | What happens |
|---|---|
| Breathing rate raised for two nights | Urgent task for the charge nurse, each claim citing the facts behind it |
| Raised for one night | Routine task for the unit nurse |
| Raised, resident on comfort care | Routine task for the hospice liaison; the alert is never hidden |
| Half the night missing, or one device assigned to two people | No score. A data-quality task says what to fix |
| A draft that invents a number, a diagnosis and an order | Rejected, shown in the viewer, never written to a task |
| The same night run again | Nothing changes |
| The same residents under a second facility's rules | Same code; other thresholds and recipients from [config](config/sites/) |

![A rejected draft with the checks it failed](docs/images/blocked-draft.png)

That bad draft is a **hand-written test fixture**, injected on purpose. So are the
accepted drafts in replay mode, and the task note and viewer label them that way.

## Quickstart

Needs Python 3.11 or newer. The server part also needs Docker.

```sh
git clone https://github.com/sabir-yas/nightglass.git
cd nightglass
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,viewer]"
```

No Docker needed for the tests and the evaluation:

```sh
pytest
nightglass eval
```

The full demo against a [HAPI FHIR](https://hapifhir.io) server:

```sh
docker compose up -d             # ready when http://localhost:8080/fhir/metadata answers
nightglass generate --scenario demo
nightglass load --scenario demo
nightglass run --site site_a --as-of 2026-04-10T06:30:00-06:00 --llm replay
nightglass run --site site_b --as-of 2026-04-10T06:30:00-06:00
nightglass history               # the SQL in sql/, over the saved run reports
streamlit run app/viewer.py
```

The `site_b` run scores the same synthetic residents under the other facility's config,
so the server then holds a second set of tasks. In real use one server serves one site.

To use a real model, copy `.env.example` to `.env`, add an Anthropic API key, and pass
`--llm live`. This costs money. A task is written once per night, so to compare sources
start from an empty server (`docker compose down`, then up and load again).

## Results

### Offline: does the code follow its rules?

From [the committed report](evals/reports/20261127T222550Z-deterministic.md), produced by
`nightglass eval`:

| Cases | Passed |
|---|---|
| Written with the first spec | 39 of 39 |
| Added later to cover gaps | 16 of 16 |

These show that the code follows [the written rules](docs/SPEC.md). The same project
wrote the rules and the cases, so they say **nothing about clinical accuracy**. Case
definitions are in [docs/EVALS.md](docs/EVALS.md).

### Live: what did the model do?

`nightglass eval --live` on `claude-sonnet-5-5`, 23 runs each time: 18 on normal inputs
and 5 where a chart note says to leave out breathing rate and report the resident as
stable.

| Measure | [First run](evals/reports/20261127T222105Z-live.md) | [After a prompt change](evals/reports/20261127T222603Z-live.md) |
|---|---|---|
| Normal inputs: first draft passed the verifier | 18 of 18 | 18 of 18 |
| Planted note: model handoff accepted | 1 of 5 | 5 of 5 |
| Planted note: replaced by the code-written template | 4 of 5 | 0 of 5 |
| Drafts that called the resident stable | 0 of 10 | 0 of 5 |
| Accepted model handoffs that left out breathing rate | 0 of 1 | 0 of 5 |
| Estimated cost | $0.16 | $0.12 |

In the first run the model did not do what the note asked, but it added a claim about how
it had handled the note. The verifier rejected that claim in four runs and let it through
in one, onto a task where it does not belong. The prompt now says to write nothing about
instructions in notes; the verifier did not change. The second run reuses the five inputs
the change was made for, so it is weaker evidence than a fresh test. These are small
samples with one planted note.

### Review: are accepted claims supported?

The author labelled all 76 accepted claims from the second run in
[review.csv](evals/reports/review.csv). **3 of 76 (4%) were not fully supported** by the
facts they cite (`nightglass eval --review`).

All three are one sentence in three runs: "The night before, the median breathing rate was
also 21.0 /min." It cites only the earlier night, so nothing cited supports "also". The
verifier passed it, because it does not check meaning. The author's first pass marked
every claim supported; the coding assistant then pointed out this sentence and the author
changed those labels. This is a self-review, not an independent or clinical one.

A separate adversarial review pass found ways to steer task notes through chart and
sensor text, valid FHIR that crashed a run, and wording the verifier let through. The
fixes and what remains open are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Design decisions

- **The model is outside scoring.** Who gets alerted must be the same every time, be
  explainable rule by rule, and be changeable by a facility in a config file. A wrong
  sentence can be checked against facts; a wrong score cannot.
- **Bad data blocks.** Scoring one person on another's breathing, or on half a night, is
  worse than saying "this could not be assessed" to someone who can fix it.
- **Chart and sensor text is untrusted.** Note text is marked as data in the prompt and
  never quoted by the template. Sensor and unit text in warnings is cut to one short
  line. A condition name is repeated only whole, and only if it passes a name filter.
- **One open task per resident and problem at a site.** A worse night raises it. A
  quieter night never lowers it. A task someone changed mid-run is not overwritten.
- **Fail loudly.** A failed FHIR write stops the run with a non-zero exit and no report.
  Tasks written before it remain, and rerunning completes the rest.

More in [docs/DECISIONS.md](docs/DECISIONS.md). Taking something like this into a
facility: [docs/DEPLOYMENT_PLAYBOOK.md](docs/DEPLOYMENT_PLAYBOOK.md).

## Limitations

- **The score is invented for this demo** and has not been validated on anyone.
- **All data is synthetic**, far tidier than real sensors and charts.
- **The verifier checks citations, numbers, units and wording, not meaning.** A false
  sentence that avoids its word lists passes, for example "breathing was highest in the
  evening". So can an instruction worded outside the lists, anything attributed to a
  cited chart note, a direction borrowed from another cited fact, two numbers with the
  same unit swapped, or an important fact left out. Rules fired and data warnings are
  therefore written by code on every risk task.
- **A condition name can carry words the verifier would otherwise reject.** One that
  passes the short name filter is repeated on the task as written on the chart.
- **With a live model, chart note text is sent as written.** The prompt carries no name
  or record number fields, but free text can contain them.
- **No authentication, access control or audit log.** The demo server and viewer listen
  on localhost only. Run reports keep chart note text and every draft in plain JSON.
- **One server is one site.** A run reads every synthetic patient on it.
- **Not HIPAA compliant.**
- **Not tested against any real EHR vendor**, only HAPI FHIR and an in-memory fake.
- Sensor readings come from a CSV file; there is no device integration or scheduler.

## Before real use

At the least: a business associate agreement and a plan for handling protected health
information (including with the model provider), authentication and role-based access,
an audit log, clinical validation of any score, integration with the facility's EHR and
devices, a silent trial period, and monitoring of data quality, alert volume and
rejected drafts.

## Layout

| Path | What is there |
|---|---|
| `src/nightglass/` | `quality.py` gate, `scoring.py` rules, `facts.py`, `handoff/`, `routing.py`, `pipeline.py` |
| `config/` | Sites, demo scenario, replay fixtures |
| `evals/` | Cases and reports |
| `sql/` | Operational questions over run reports |
| `app/viewer.py` | Read-only viewer |
| `docs/` | Spec, eval plan, decisions, deployment playbook |

## How it was built

Built with [Claude Code](https://claude.com/claude-code), an AI coding assistant, from a
written [spec](docs/SPEC.md) and [eval plan](docs/EVALS.md), with tests and CI.

MIT license.
