"""Run each deterministic case through the real path, offline.

Scenario -> generated resources -> fake FHIR server -> the same `pipeline.run` the CLI
uses. Only the network is faked.
"""

import json
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from typer.testing import CliRunner

from nightglass import pipeline
from nightglass.cli import app
from nightglass.config import ROOT, load_site
from nightglass.facts import Fact
from nightglass.fhir.client import FhirClient
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.handoff.llm import Bundle, Generation
from nightglass.handoff.template import template_draft
from nightglass.handoff.verify import verify
from nightglass.records import write_readings
from nightglass.synth.generate import as_of_for, readings_for, resources_for
from nightglass.synth.scenario import Scenario

CASE_DIR = ROOT / "evals" / "cases"
FIRST_MORNING = "2026-04-10"
PIPELINE_GROUPS = ("quality", "scoring", "routing")
# Nothing listens on the discard port, so the connection is refused at once.
UNREACHABLE = "http://127.0.0.1:9/fhir"


@dataclass(frozen=True)
class Result:
    group: str
    id: str
    title: str
    added: bool  # written after the first spec
    passed: bool | None  # None: recorded only, never counted
    details: tuple[str, ...]  # mismatches, or what was recorded


def load_cases(name: str):
    return yaml.safe_load((CASE_DIR / f"{name}.yaml").read_text(encoding="utf-8"))


def scenario_for(residents: list[dict], site_id: str, days_later: int = 0) -> Scenario:
    """The defaults in docs/EVALS.md, plus whatever each listed resident changes."""
    filled = []
    for number, changes in enumerate(residents, 1):
        defaults = {
            "id": f"res-{number}",
            "mrn": f"NG-{number:04}",
            "given": f"Case{number}",
            "family": "Resident",
            "birth_date": f"1940-01-{number:02}",
            "device": f"dev-{number}",
        }
        filled.append({**defaults, **changes})
    scenario = Scenario.model_validate(
        {
            "name": "case",
            "site": site_id,
            "morning": FIRST_MORNING,
            "seed": 7,
            "residents": filled,
        }
    )
    return scenario.model_copy(update={"morning": scenario.morning + timedelta(days=days_later)})


class SpyLLM:
    """Stands in for a model, so a case can assert whether one was called."""

    mode, model = "spy", None

    def __init__(self):
        self.called: set[str] = set()

    def generate(self, bundle: Bundle, failures=()) -> Generation:
        self.called.add(bundle.resident_key)
        return Generation(template_draft(bundle.facts))


def _observed(report: dict, entry: dict, llm: SpyLLM, tasks: dict, first_refs: dict) -> dict:
    """Everything a case may expect about one resident, under the names the files use."""
    scored, task = entry["score"], entry["task"] or {}
    first = first_refs.setdefault(entry["key"], task.get("ref"))
    return {
        "status": entry["status"],
        "checks": [c["id"] for c in entry["checks"]],
        "coverage": entry["night"]["coverage"],
        "rows_used": entry["night"]["rows_used"],
        "temp_c": entry["vitals"].get("temp"),
        "spo2": entry["vitals"].get("spo2"),
        "rules": [r["id"] for r in scored["rules"]] if scored else [],
        "score": scored["points"] if scored else None,
        "band": scored["band"] if scored else None,
        "task": task.get("kind", "none"),
        "action": task.get("action", "none"),
        "owner": task.get("owner"),
        "priority": task.get("priority"),
        "notes": len(task.get("notes", [])),
        "same_task": task.get("ref") == first,
        "tasks": len(tasks),
        "llm_call": entry["key"] in llm.called,
        "unmatched": len(report["unmatched"]),
    }


def _compare(expected: dict, actual: dict, where: str) -> list[str]:
    return [
        f"{where}{name}: expected {value!r}, got {actual.get(name)!r}"
        for name, value in expected.items()
        if name not in actual or actual[name] != value  # a misspelled name fails
    ]


def _complete_all_tasks(server: FakeFhir) -> None:
    for ref, resource in server.resources.items():
        if ref.startswith("Task/"):
            resource["status"] = "completed"


def _pipeline_case(case: dict, site_id: str, expected: dict | None) -> list[str]:
    """Run the case's steps against one server. A case without steps is a single run."""
    server = FakeFhir()
    llm, first_refs, mismatches = SpyLLM(), {}, []
    steps = case.get("steps", [{"expect": expected}])
    with FhirClient("http://fake/fhir", transport=server.transport()) as client:
        for number, step in enumerate(steps, 1):
            if step.get("complete_tasks"):
                _complete_all_tasks(server)
            residents = step.get("residents", case.get("residents", [{}]))
            site = load_site(step.get("site", site_id))
            tz = ZoneInfo(site.timezone)
            scenario = scenario_for(residents, site.site_id, step.get("days_later", 0))
            load(client, resources_for(scenario, tz))
            readings = [r for p in scenario.residents for r in readings_for(scenario, p, tz)]
            llm.called.clear()
            report = pipeline.run(client, site, as_of_for(scenario, tz), readings, llm)
            tasks = {r: t for r, t in server.resources.items() if r.startswith("Task/")}
            if len(report["residents"]) != len(residents):
                mismatches.append(f"step {number}: not every resident was assessed")
            for entry in report["residents"]:
                actual = _observed(report, entry, llm, tasks, first_refs)
                where = f"step {number} {entry['key']} " if len(steps) > 1 else f"{entry['key']} "
                mismatches += _compare(step["expect"], actual, where)
    return mismatches


def _unreachable_case(case: dict) -> list[str]:
    """Through the real command line: exit code, message, and no report left behind."""
    with tempfile.TemporaryDirectory() as folder:
        sensor, reports = Path(folder) / "sensor.csv", Path(folder) / "reports"
        write_readings(sensor, [])
        outcome = CliRunner().invoke(
            app,
            ["run", "--site", "site_a", "--as-of", f"{FIRST_MORNING}T06:30:00-06:00"]
            + ["--sensor", str(sensor), "--out", str(reports)],
            env={"FHIR_BASE_URL": UNREACHABLE},
        )
        actual = {
            "exit_code": outcome.exit_code,
            "reports": len(list(reports.glob("*"))),
            "error": "cannot reach FHIR server"
            if "cannot reach FHIR server" in outcome.output
            else outcome.output.strip(),
        }
    return _compare(case["expect"], actual, "")


def _verifier_case(case: dict, facts: tuple[Fact, ...]) -> tuple[bool | None, list[str]]:
    if case.get("template"):
        output = template_draft(facts)
    else:
        output = case.get("raw") or json.dumps(case["output"])
    failures = verify(output, facts)[1]
    ids = sorted({f.id for f in failures})
    if case["expect"] == "record":
        found = "; ".join(f"{f.id} {f.message}" for f in failures) or "passed every check"
        return None, [found]
    if ids == case["expect"]["fails"]:
        return True, []
    return False, [f"expected to fail {case['expect']['fails']}, failed {ids}"]


def _guarded(check):
    """A case that crashes is a failed case in the report, not a lost report."""
    try:
        return check()
    except Exception as error:  # reported, never swallowed
        return False, [f"crashed: {type(error).__name__}: {error}"]


def run_case(group: str, case: dict, facts: tuple[Fact, ...] = ()) -> list[Result]:
    def result(case_id: str, check) -> Result:
        passed, details = _guarded(check)
        added = case.get("added", False)
        return Result(group, case_id, case["title"], added, passed, tuple(details))

    def as_check(find):
        def check():
            mismatches = find()
            return not mismatches, mismatches

        return check

    if group == "verifier":
        return [result(case["id"], lambda: _verifier_case(case, facts))]
    if case.get("unreachable"):
        return [result(case["id"], as_check(lambda: _unreachable_case(case)))]
    if "expect_by_site" not in case:
        find = lambda: _pipeline_case(case, case.get("site", "site_a"), case.get("expect"))  # noqa: E731
        return [result(case["id"], as_check(find))]

    # One case, several sites: it passes only if every site does.
    def every_site():
        found = []
        for site_id, expected in case["expect_by_site"].items():
            found += [f"{site_id} {m}" for m in _pipeline_case(case, site_id, expected)]
        return found

    return [result(case["id"], as_check(every_site))]


def run_all() -> list[Result]:
    results = []
    for group in PIPELINE_GROUPS:
        for case in load_cases(group):
            results += run_case(group, case)
    verifier = load_cases("verifier")
    facts = tuple(Fact(**fact) for fact in verifier["bundle"])
    for case in verifier["cases"]:
        results += run_case("verifier", case, facts)
    return results
